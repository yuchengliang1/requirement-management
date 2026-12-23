"""C. Orthographic first occupied voxel per visible layer, sampled in RAS+ mm."""

from dataclasses import replace
from itertools import product
import numpy as np
from vtkmodules.util.numpy_support import numpy_to_vtk, vtk_to_numpy
from vtkmodules.vtkCommonDataModel import vtkImageData
from vtkmodules.vtkImagingCore import vtkImageReslice
from vtkmodules.vtkImagingGeneral import vtkImageGaussianSmooth
from PySide6.QtGui import QImage
from .planes import Slices
from .overlay import Overlay


class ModelSlices:
    draw_marks = Overlay.draw_marks

    def __init__(self, volume, items):
        self.images = {obj.region.number: Slices(replace(volume, pixels=obj.mask)) for obj in items}
        self.points = ()
        self.styles = ()

    def render(self, canvas, gray):
        a = np.repeat(gray[:, :, None], 3, axis=2).astype(np.float32)
        for n, color, opacity in self.styles:
            m = (
                canvas.slices.read(canvas.plane, canvas.index, self.images[n].image, nearest=True)
                > 0
            )
            interior = m.copy()
            interior[1:] &= m[:-1]
            interior[:-1] &= m[1:]
            interior[:, 1:] &= m[:, :-1]
            interior[:, :-1] &= m[:, 1:]
            alpha = opacity * 0.0035
            c = np.asarray(color)
            a[m] = (1 - alpha) * a[m] + alpha * c
            a[m & ~interior] = c
        rgb = np.ascontiguousarray(a, dtype=np.uint8)
        h, w = gray.shape
        return QImage(rgb.data, w, h, rgb.strides[0], QImage.Format.Format_RGB888).copy()


def shade(depth, step):
    # A weighted blur smooths voxel steps only for lighting. The depth used by
    # picking, clipping and compositing remains the actual nearest hit.
    hit = np.isfinite(depth)
    h, w = depth.shape
    raw = np.where(hit, depth, 0)
    source = vtkImageData()
    source.SetDimensions(w, h, 1)
    channels = np.stack((raw, hit), axis=-1).reshape(-1, 2).astype(np.float32)
    source.GetPointData().SetScalars(numpy_to_vtk(channels, deep=False))
    blur = vtkImageGaussianSmooth()
    blur.SetDimensionality(2)
    blur.SetStandardDeviations(np.clip(0.74 / step, 1.1, 3.0), np.clip(0.74 / step, 1.1, 3.0), 0)
    blur.SetRadiusFactors(2.5, 2.5, 0)
    blur.SetInputData(source)
    blur.Update()
    weights = vtk_to_numpy(blur.GetOutput().GetPointData().GetScalars()).reshape(h, w, 2)
    smooth = weights[:, :, 0] / np.maximum(weights[:, :, 1], 1e-6)
    dy, dx = np.gradient(smooth, step)
    nz = 1 / np.sqrt(1 + dx * dx + dy * dy)
    diffuse = np.clip((0.79 - 0.34 * dx - 0.50 * dy) * nz, 0, 1)
    gloss = np.clip((0.94 - 0.19 * dx - 0.27 * dy) * nz, 0, 1) ** 19
    shadow = np.zeros_like(raw)
    offset = max(2, len(depth) // 35)
    padded = np.pad(depth, offset, constant_values=np.inf)
    for i, j in ((0, 1), (1, 0), (1, 2), (2, 1)):
        x, y = j * offset, i * offset
        shadow += np.clip((raw - padded[y : y + h, x : x + w]) / (offset * step * 2.2), 0, 1)
    return (0.33 + 0.7 * diffuse + 0.1 * gloss) * (1 - 0.17 * shadow)


def _corners(g, obj):
    return np.array([g.world(p) for p in product(*[(a - 0.5, b + 0.5) for a, b in obj.bounds])])


def _first(g, obj, axes, center, size, span, clip, origin, dz):
    # Crop to a conservative screen rectangle and use a contiguous ray as the
    # fastest dimension. At most one bounded uint8 sampling grid at a time.
    xyz = (_corners(g, obj) - center) @ axes.T
    low, high = xyz.min(axis=0), xyz.max(axis=0)
    step = span / size
    x, y = np.clip(np.floor(low[:2] / step + size / 2).astype(int), 0, size)
    right, bottom = np.clip(np.ceil(high[:2] / step + size / 2).astype(int), 0, size)
    width, height = right - x, bottom - y
    depth = np.full((size, size), np.inf, np.float32)
    if not width or not height:
        return depth
    u, v = ((x + 0.5 - size / 2) * step, (y + 0.5 - size / 2) * step)
    # Keep coincident surfaces on the exact same sampling lattice.
    start = int(np.floor((low[2] - origin) / dz))
    count = max(1, int(np.ceil((high[2] - origin) / dz)) - start)
    front = origin + (start + 0.5) * dz
    data = vtkImageData()
    data.SetDimensions(*g.shape)
    buf = obj.mask.ravel(order="F")
    data.GetPointData().SetScalars(numpy_to_vtk(buf, deep=False))
    reader = vtkImageReslice()
    reader.SetInputData(data)
    reader.SetOutputDimensionality(3)
    inverse = g.inverse[:3, :3]
    reader.SetResliceAxesDirectionCosines(*(inverse @ axes[[2, 0, 1]].T).T.ravel())
    reader.SetResliceAxesOrigin(*(inverse @ center + g.inverse[:3, 3]))
    reader.SetOutputOrigin(front, u, v)
    reader.SetOutputSpacing(dz, step, step)
    reader.SetOutputExtent(0, count - 1, 0, width - 1, 0, height - 1)
    reader.SetInterpolationModeToNearestNeighbor()
    reader.SetBackgroundLevel(0)
    reader.Update()
    rays = vtk_to_numpy(reader.GetOutput().GetPointData().GetScalars()).reshape(
        height, width, count
    )
    if clip:
        axis, sign, value = clip
        base = (
            center[axis]
            - value
            + axes[0, axis] * (u + np.arange(width) * step)
            + axes[1, axis] * (v + np.arange(height)[:, None] * step)
        )
        z = axes[2, axis] * (front + np.arange(count) * dz)
        # Apply the plane to ray samples in world space, even for oblique MRI.
        for start in range(0, height, 16):
            rows = slice(start, start + 16)
            rays[rows] *= sign * base[rows, :, None] >= -sign * z - 1e-7
    a, b = np.indices((height, width))
    first = rays.argmax(axis=2)
    depth[y:bottom, x:right] = np.where(rays[a, b, first], front + first * dz, np.inf)
    return depth


def render_models(g, items, styles, yaw, pitch, clip=None, size=480):
    a, b = np.deg2rad([yaw, pitch])
    u = np.array([np.cos(a), np.sin(a), 0.0])
    w = np.array([-np.sin(a) * np.cos(b), np.cos(a) * np.cos(b), -np.sin(b)])
    axes = np.stack([u, np.cross(w, u), w])
    by_number = {obj.region.number: obj for obj in items}
    visible = [by_number[n] for n, _, _ in styles]
    corners = np.concatenate([_corners(g, obj) for obj in visible or items])
    center = (corners.max(axis=0) + corners.min(axis=0)) / 2
    span = float(np.abs((corners - center) @ axes[:2].T).max() * 2.06)
    extent = (corners - center) @ w
    origin = extent.min()
    length = extent.max() - origin
    dz = length / np.clip(np.ceil(length / (0.5 * min(g.spacing))), 2, 400)
    depths, lights, colors, alphas = [], [], [], []
    for n, color, alpha in styles:
        d = _first(g, by_number[n], axes, center, size, span, clip, origin, dz)
        depths.append(d)
        lights.append(shade(d, span / size))
        colors.append(color)
        alphas.append(alpha / 100)
    distance = np.full((size, size), np.nan, np.float32)
    rgb = np.empty((size, size, 3), np.float32)
    rgb[:] = (5, 10, 17)
    if depths:
        d = np.stack(depths)
        light = np.stack(lights)
        colors = np.asarray(colors, dtype=np.float32)
        alphas = np.asarray(alphas, dtype=np.float32)
        # Back to front. Equal-depth voxels use the later layer on top.
        order = np.argsort(-d, axis=0, kind="stable")
        rows, cols = np.indices((size, size))
        for i in order:
            valid = np.isfinite(d[i, rows, cols])
            weight = (alphas[i] * valid)[:, :, None]
            rgb = rgb * (1 - weight) + colors[i] * (weight * light[i, rows, cols, None])
        distance = d.min(axis=0)
        distance[~np.isfinite(distance)] = np.nan
    return np.clip(rgb, 0, 255).astype(np.uint8), center, axes, span, distance
