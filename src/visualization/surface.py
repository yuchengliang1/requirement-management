"""C3. Orthographic first-hit projection of an intensity threshold, in RAS mm."""

import numpy as np
from vtkmodules.util.numpy_support import numpy_to_vtk, vtk_to_numpy
from vtkmodules.vtkCommonDataModel import vtkImageData
from vtkmodules.vtkImagingCore import vtkImageReslice
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QImage, QPainter, QColor, QPen, QFont
from PySide6.QtWidgets import QWidget
from .overlay import paint_labels


def surface(volume, yaw, pitch, threshold, size=400, layer=None):
    g = volume.geometry
    center = g.world((np.array(g.shape) - 1) * 0.5)
    a, b = np.deg2rad([yaw, pitch])
    u = np.array([np.cos(a), np.sin(a), 0.0])
    w = np.array([-np.sin(a) * np.cos(b), np.cos(a) * np.cos(b), -np.sin(b)])
    v = np.cross(w, u)
    axes = np.stack((u, v, w))
    lengths = np.abs(axes @ g.affine[:3, :3]) @ np.array(g.shape)
    span = max(lengths[0], lengths[1]) * 1.03
    depth = size // 2
    step = span / size
    dz = lengths[2] / (depth - 1)
    volume_data = vtkImageData()
    volume_data.SetDimensions(*g.shape)
    buf = volume.pixels.ravel(order="F")
    volume_data.GetPointData().SetScalars(numpy_to_vtk(buf, deep=False))
    sampler = vtkImageReslice()
    sampler.SetInputData(volume_data)
    sampler.SetOutputDimensionality(3)
    dirs = g.inverse[:3, :3] @ axes.T
    sampler.SetResliceAxesDirectionCosines(*dirs.T.ravel())
    sampler.SetResliceAxesOrigin(*((np.array(g.shape) - 1) * 0.5))
    sampler.SetOutputOrigin(-span / 2 + step / 2, -span / 2 + step / 2, -lengths[2] / 2)
    sampler.SetOutputSpacing(step, step, dz)
    sampler.SetOutputExtent(0, size - 1, 0, size - 1, 0, depth - 1)
    sampler.SetInterpolationModeToLinear()
    sampler.SetBackgroundLevel(-3.4e38)
    sampler.Update()
    field = vtk_to_numpy(sampler.GetOutput().GetPointData().GetScalars()).reshape(depth, size, size)
    solid = field >= threshold
    hit = solid.any(axis=0)
    z = solid.argmax(axis=0)
    y, x = np.indices(z.shape)
    before = field[np.maximum(z - 1, 0), y, x].astype(float)
    after = field[z, y, x].astype(float)
    frac = np.divide(
        after - threshold, after - before, out=np.zeros_like(after), where=after > before
    )
    distance = (z - np.clip(frac, 0, 1)) * dz - lengths[2] / 2
    distance[~hit] = lengths[2] / 2
    # Smooth only for shading. Picking uses the interpolated first crossing.
    smooth = distance.copy()
    shadow = np.zeros_like(distance)
    for axis in (0, 1):
        for sign in (-1, 1):
            shadow += np.clip(
                (distance - np.roll(distance, sign * max(2, size // 38), axis)) / (12 * step), 0, 1
            )
            smooth += (np.roll(distance, sign, axis) - distance) * 0.16
    dy, dx = np.gradient(smooth, step)
    nz = 1 / np.sqrt(dx * dx + dy * dy + 1)
    diffuse = np.clip((0.81 - 0.33 * dx - 0.48 * dy) * nz, 0, 1)
    light = (0.28 + 0.67 * diffuse + 0.08 * (1 - nz) ** 3) * (1 - 0.175 * shadow)
    rgb = (light[..., None] * [201, 221, 237]).astype(np.uint8)
    rgb[~hit] = [5, 10, 17]
    distance[~hit] = np.nan
    if layer is not None:
        moving, inverse, cut, opacity = layer
        # Same camera, inverse mapping from reference RAS to moving IJK.
        del field, solid, sampler
        data = vtkImageData()
        data.SetDimensions(*moving.geometry.shape)
        arr = moving.pixels.ravel(order="F")
        data.GetPointData().SetScalars(numpy_to_vtk(arr, deep=False))
        mip = vtkImageReslice()
        mip.SetInputData(data)
        mip.SetOutputDimensionality(2)
        dirs = inverse[:3, :3]
        mip.SetResliceAxesDirectionCosines(*(dirs @ axes.T).T.ravel())
        mip.SetResliceAxesOrigin(*(dirs @ center + inverse[:3, 3]))
        mip.SetOutputOrigin(-span / 2 + step / 2, -span / 2 + step / 2, 0)
        mip.SetOutputSpacing(step, step, dz)
        mip.SetOutputExtent(0, size - 1, 0, size - 1, 0, 0)
        mip.SetSlabNumberOfSlices(depth + 1)
        mip.SetSlabModeToMax()
        mip.SetInterpolationModeToLinear()
        mip.SetBackgroundLevel(-3.4e38)
        mip.Update()
        maximum = vtk_to_numpy(mip.GetOutput().GetPointData().GetScalars()).reshape(size, size)
        lo, hi = moving.limits
        weight = (
            np.clip((np.maximum(maximum, cut) - cut) / max((hi - lo) * 0.08, 1e-6), 0, 1)[
                :, :, None
            ]
            * opacity
        )
        rgb = (rgb * (1 - weight) + np.array([255, 166, 73]) * weight).astype(np.uint8)
    return rgb, center, axes, span, distance


class Projection(QWidget):
    empty_text = "当前阈值没有可见表面"
    rotated = Signal(float, float)
    picked = Signal(object)

    def __init__(self):
        super().__init__()
        self.buffer = None
        self.study_points = ()
        self.anchor = None
        self.marker = self.cursor = None
        self.zoom = 1.0
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def bind(self, buffer):
        self.buffer = buffer
        if buffer:
            rgb = buffer[0]
            self.image = QImage(
                rgb.data, len(rgb), len(rgb), rgb.strides[0], QImage.Format.Format_RGB888
            ).copy()
        self.update()

    def area(self):
        n = min(self.width(), self.height()) * self.zoom
        return QRectF((self.width() - n) / 2, (self.height() - n) / 2, n, n)

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#050a11"))
        if self.buffer is not None:
            rgb, center, axes, span, depth = self.buffer
            area = self.area()
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.drawImage(area, self.image)
            p.setFont(QFont("Consolas", 10))
            for xyz, color, radius in [(self.cursor, "#66e8de", 5), (self.marker, "#ffc566", 10)]:
                if xyz is None:
                    continue
                u, v, w = axes @ (xyz - center) * area.width() / span
                c = area.center() + QPointF(u, v)
                p.setPen(QPen(QColor(color), 2))
                p.drawEllipse(c, radius, radius)
                if radius == 5:
                    for d in [QPointF(10, 0), QPointF(0, 10)]:
                        p.drawLine(c - d, c + d)
            labels = []
            for name, world in self.study_points:
                u, v, _ = axes @ (world - center) * area.width() / span
                spot = area.center() + QPointF(u, v)
                labels.append((name, spot))
            paint_labels(p, labels, self.width(), self.height())
            origin = QPointF(77, self.height() - 72)
            for i, (name, color) in enumerate(zip("RAS", ("#ffac83", "#64ddc6", "#b6a2ff"))):
                p.setPen(QPen(QColor(color), 2))
                d = QPointF(*axes[:2, i])
                p.drawLine(origin, origin + d * 38)
                p.drawText(origin + d * 52 + QPointF(-4, 4), name)
            p.setPen(QColor("#94a9be"))
            p.drawText(18, 28, f"{self.zoom:.1f}x    /    {span/self.zoom:.1f} mm")
            if not np.isfinite(depth).any():
                p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.empty_text)
        p.end()

    def mousePressEvent(self, event):
        self.anchor = event.position()
        self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self.anchor is not None:
            delta = event.position() - self.anchor
            self.anchor = event.position()
            self.rotated.emit(delta.x() * 0.55, delta.y() * 0.55)

    def mouseReleaseEvent(self, event):
        self.anchor = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mouseDoubleClickEvent(self, event):
        if self.buffer is None:
            return
        _, center, axes, span, depth = self.buffer
        r = self.area()
        q = (event.position() - r.topLeft()) / r.width()
        x, y = int(np.floor(q.x() * len(depth))), int(np.floor(q.y() * len(depth)))
        if 0 <= x < len(depth) and 0 <= y < len(depth) and np.isfinite(depth[y, x]):
            self.picked.emit(
                center
                + axes.T
                @ [
                    ((x + 0.5) / len(depth) - 0.5) * span,
                    ((y + 0.5) / len(depth) - 0.5) * span,
                    depth[y, x],
                ]
            )

    def wheelEvent(self, event):
        self.zoom = min(3.0, max(0.6, self.zoom + (0.1 if event.angleDelta().y() > 0 else -0.1)))
        self.update()
