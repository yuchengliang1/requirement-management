"""E. Bounded connected selections in a physical ball around a seed voxel."""

import numpy as np
import SimpleITK as sitk
from platform_core.models import Problem


def area(volume, idx, radius, bounds=None):
    g = volume.geometry
    if (
        not 0.2 <= radius <= 80
        or len(idx) != 3
        or not all(type(i) is int and 0 <= i < n for i, n in zip(idx, g.shape))
    ):
        raise Problem("请核对球半径和种子位置。")
    reach = np.ceil(radius * np.linalg.norm(g.inverse[:3, :3], axis=1)).astype(int)
    start = np.maximum(0, np.array(idx) - reach)
    end = np.minimum(g.shape, np.array(idx) + reach + 1)
    if np.prod(end - start) > 16000000:
        raise Problem("计算区域过大，请减小半径。")
    box = tuple(slice(int(a), int(b)) for a, b in zip(start, end))
    seed = np.subtract(idx, start)
    coords = np.ogrid[tuple(slice(int(a - i), int(b - i)) for a, b, i in zip(start, end, idx))]
    dist = np.zeros(tuple(end - start), np.float32)
    for row in g.affine[:3, :3]:
        dist += sum(r * x for r, x in zip(row, coords)) ** 2
    local = dist <= radius * radius
    limited = False
    if bounds:
        low, high = bounds
        if not low <= volume.pixels[idx] <= high:
            raise Problem("十字线强度超出选取范围，请调整下限和上限。")
        src = volume.pixels[box]
        valid = local & (src >= low) & (src <= high)
        image = sitk.GetImageFromArray(valid.transpose(2, 1, 0).astype(np.uint8))
        result = sitk.ConnectedThreshold(image, [tuple(map(int, seed))], 1, 1, 1)
        local = sitk.GetArrayFromImage(result).transpose(2, 1, 0).astype(bool)
        limited = bool(np.any(dist[local] >= max(0, radius - max(g.spacing)) ** 2))
    if any(np.take(local, [0, -1], axis=i).any() for i in range(3)):
        limited = True
    return box, local, limited
