"""Reslice the original IJK grid on orthogonal RAS planes (all distances in mm)."""

from dataclasses import dataclass
from itertools import product

import numpy as np
from vtkmodules.util.numpy_support import numpy_to_vtk, vtk_to_numpy
from vtkmodules.vtkCommonDataModel import vtkImageData
from vtkmodules.vtkImagingCore import vtkImageReslice


@dataclass(frozen=True)
class Plane:
    title: str
    english: str
    color: str
    horizontal: int
    vertical: int
    normal: int
    direction: int
    letters: str  # left, right, top, bottom


PLANES = (
    Plane("轴位", "AXIAL", "#40d9c6", 0, 1, 2, 1, "LRAP"),
    Plane("冠状位", "CORONAL", "#ffb363", 0, 2, 1, 1, "LRSI"),
    Plane("矢状位", "SAGITTAL", "#a795ff", 1, 2, 0, -1, "APSI"),
)


class Slices:
    def __init__(self, volume):
        self.volume = volume  # Own the NumPy buffer for the lifetime of the VTK handle.
        self.geo = g = volume.geometry
        self.image = vtkImageData()
        self.image.SetDimensions(*g.shape)
        self.buffer = volume.pixels.ravel(order="F")
        self.image.GetPointData().SetScalars(numpy_to_vtk(self.buffer, deep=False))
        corners = np.array([g.world(c) for c in product(*[(0, n - 1) for n in g.shape])])
        self.low = corners.min(axis=0)
        self.high = corners.max(axis=0)
        self.span = self.high - self.low
        density = np.linalg.norm(g.inverse[:3, :3], axis=0)
        self.size = np.clip(np.rint(self.span * density).astype(int) + 1, 2, 1024)
        self.step = self.span / (self.size - 1)

    def position(self, plane, index):
        world = self.geo.world(index)
        u, v = plane.horizontal, plane.vertical
        x = (world[u] - self.low[u]) if plane.direction > 0 else (self.high[u] - world[u])
        return x / self.step[u], (self.high[v] - world[v]) / self.step[v]

    def pick(self, plane, index, x, y):
        world = self.geo.world(index)
        u, v = plane.horizontal, plane.vertical
        start = self.low[u] if plane.direction > 0 else self.high[u]
        world[u] = start + x * plane.direction * self.step[u]
        world[v] = self.high[v] - y * self.step[v]
        return self.geo.index(world)

    def slice_axis(self, plane):
        # Step along the native axis most closely aligned to the plane normal.
        cosines = self.geo.affine[plane.normal, :3] / self.geo.spacing
        axis = int(np.argmax(np.abs(cosines)))
        return axis, 1 if cosines[axis] > 0 else -1

    def read(self, plane, index, source=None, transform=None, nearest=False):
        u, v, n = plane.horizontal, plane.vertical, plane.normal
        origin = self.high.copy()
        if plane.direction > 0:
            origin[u] = self.low[u]
        origin[n] = self.geo.world(index)[n]
        # VTK index space has unit spacing and zero origin. Convert RAS exactly once.
        if transform is None:
            transform = self.geo.inverse
        dirs = transform[:3, :3]
        reader = vtkImageReslice()
        reader.SetInputData(self.image if source is None else source)
        reader.SetOutputDimensionality(2)
        reader.SetResliceAxesDirectionCosines(
            *(dirs[:, u] * plane.direction), *(-dirs[:, v]), *dirs[:, n]
        )
        reader.SetResliceAxesOrigin(*(dirs @ origin + transform[:3, 3]))
        reader.SetOutputOrigin(0, 0, 0)
        reader.SetOutputSpacing(self.step[u], self.step[v], 1)
        reader.SetOutputExtent(0, int(self.size[u]) - 1, 0, int(self.size[v]) - 1, 0, 0)
        if nearest:
            reader.SetInterpolationModeToNearestNeighbor()
        else:
            reader.SetInterpolationModeToLinear()
        reader.SetBackgroundLevel(0 if nearest else -3.4e38)
        reader.Update()
        return (
            vtk_to_numpy(reader.GetOutput().GetPointData().GetScalars())
            .reshape(self.size[v], self.size[u])
            .copy()
        )
