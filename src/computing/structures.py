"""E. Binary MRI regions, unbiased voxel statistics and physical triangle surfaces."""

import numpy as np
from vtkmodules.util.numpy_support import numpy_to_vtk, vtk_to_numpy
from vtkmodules.vtkCommonDataModel import vtkImageData
from vtkmodules.vtkFiltersCore import vtkFlyingEdges3D
from platform_core.region import Structure, Mesh
from platform_core.models import Problem


def describe(g, r, mask):
    center = []
    bounds = []
    for i in range(3):
        weights = mask.sum(axis=tuple(j for j in range(3) if j != i))
        used = np.flatnonzero(weights)
        if not len(used):
            raise Problem("空区域无法建模。")
        center.append(float(np.arange(len(weights)) @ weights / r.count))
        bounds.append((int(used[0]), int(used[-1])))
    mask.setflags(write=False)
    return Structure(r, mask, tuple(g.world(center)), tuple(bounds))


def triangulate(g, obj):
    # Pad all six sides, including foreground touching the scan boundary.
    lower = np.array([lo for lo, _ in obj.bounds])
    roi = obj.mask[tuple(slice(lo, hi + 1) for lo, hi in obj.bounds)]
    voxels = np.pad(roi, 1)
    # Every sign change on a grid edge creates a vertex. Bound peak VTK memory
    # before allocating a surface for pathological (e.g. checkerboard) masks.
    edges = sum(np.count_nonzero(np.diff(voxels, axis=i)) for i in range(3))
    if edges > 1_250_000:
        raise Problem("区域过于复杂，单个模型超过 125 万顶点。请先清理掩膜或分区导出。")
    image = vtkImageData()
    image.SetDimensions(*voxels.shape)
    data = voxels.ravel(order="F")
    image.GetPointData().SetScalars(numpy_to_vtk(data, deep=False))
    cut = vtkFlyingEdges3D()
    cut.SetInputData(image)
    cut.ComputeNormalsOff()
    cut.ComputeScalarsOff()
    cut.SetValue(0, 0.5)
    cut.Update()
    poly = cut.GetOutput()
    if not poly.GetNumberOfPolys():
        raise Problem("无法提取三维表面。")
    ijk = vtk_to_numpy(poly.GetPoints().GetData()) + (lower - 1)
    linear = g.affine[:3, :3]
    vertices = ijk @ linear.T + g.affine[:3, 3]
    faces = vtk_to_numpy(poly.GetPolys().GetConnectivityArray()).reshape(-1, 3).copy()
    if np.linalg.det(linear) < 0:
        faces = faces[:, ::-1].copy()
    return Mesh(vertices, faces)


def compare_masks(a, b):
    common = int(np.count_nonzero(a.mask & b.mask))
    total = a.region.count + b.region.count
    return common, total - common, a.region.count - common, 2 * common / total


def combine(a, b, op):
    if op == "union":
        return a.mask | b.mask
    if op == "common":
        return a.mask & b.mask
    if op == "subtract":
        return a.mask & (1 - b.mask)
    raise Problem("请选择区域运算。")


def sample_regions(v):
    if not v.synthetic or v.geometry.shape != (168, 208, 168):
        raise Problem("仅可在内置合成体模上生成示例区域。")
    x, y, z = np.ogrid[-84:84, -104:104, -84:84]
    inside = (x / 77) ** 2 + (y / 96) ** 2 + (z / 76 - 0.02) ** 2 < 0.885**2
    outer = inside & (v.pixels > 65)
    yield "左侧外层", (52, 104, 102), outer & (x < -1)
    yield "右侧外层", (116, 104, 102), outer & (x > 1)
    yield "内部双腔", (93, 104, 84), (v.pixels < 56) & (
        (abs(x) - 9) ** 2 / 64 + (y / 41) ** 2 + (z / 14) ** 2 < 1
    )
    yield "局部选区", (118, 119, 96), outer & (
        ((x - 34) / 16) ** 2 + ((y - 15) / 23) ** 2 + ((z - 12) / 18) ** 2 < 1
    )
