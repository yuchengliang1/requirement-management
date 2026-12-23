"""Procedural, asymmetric MR-like calibration volume. Contains no medical data."""

import numpy as np


def phantom():
    shape = (168, 208, 168)
    x = (np.arange(shape[0], dtype=np.float32)[:, None, None] - 84) / 77
    y = (np.arange(shape[1], dtype=np.float32)[None, :, None] - 104) / 96
    a = np.abs(x)
    rng = np.random.default_rng(932)
    out = np.zeros(shape, dtype=np.float32, order="F")
    for k in range(0, shape[2], 8):
        z = (np.arange(k, k + 8, dtype=np.float32)[None, None, :] - 84) / 76
        r = np.sqrt(x * x + y * y + (z - 0.02) ** 2)
        skull = np.where(r < 1, 20 + 95 * np.exp(-(((r - 0.966) / 0.025) ** 2)), 0.0)
        skull += 40 * np.exp(-(((r - 0.90) / 0.009) ** 2))
        # Smooth concentric shells, a folded surface and darker paired cavities.
        u = a + 0.033 * np.sin(12 * y + 5 * z) + 0.021 * np.cos(16 * z - 4 * x)
        v = y + 0.036 * np.cos(12 * a + 4 * z)
        w = z + 0.035 * np.sin(9 * x + 10 * y)
        folds = (
            np.sin(23 * u + 8 * w)
            + 0.85 * np.sin(22 * v - 6 * u)
            + 0.78 * np.cos(21 * w + 5 * v)
            + 0.43 * np.sin(34 * (u + v + w))
        )
        radius = np.sqrt((1.13 * x) ** 2 + (1.12 * y) ** 2 + (1.20 * (z - 0.055)) ** 2)
        edge = radius + 0.044 * folds + 0.13 * np.exp(-(((folds - 0.2) / 0.27) ** 2))
        edge += (0.028 + 0.2 * np.abs(y) ** 2) * np.exp(-((x / 0.021) ** 2))
        mask = (edge < 0.988) & (r < 0.886)
        cortex = 139 + 22 * np.tanh(5 * folds) + 56 * np.tanh((0.84 - edge) * 25)
        gray = np.clip((1.12 - (a / 0.31) ** 2 - (z / 0.41) ** 2 - (y / 0.62) ** 2) * 3, 0, 1)
        cortex = (1 - gray) * cortex + gray * (154 + 19 * np.sin(15 * u + 7 * v - 6 * w))
        vent = (
            ((a - 0.102 - 0.17 * (y - 0.08) ** 2) / (0.038 + 0.04 * np.cos(8 * y) ** 2)) ** 2
            + ((y + 0.04) / 0.4) ** 2
            + ((z - 0.015 + 0.19 * y * y) / 0.117) ** 2
        )
        cortex = np.where(vent < 1, 29.0, cortex)
        arch = ((y + 0.02) / 0.42) ** 2 + ((z + 0.02) / 0.24) ** 2
        band = np.exp(-((a / 0.068) ** 2)) * np.clip((z + 0.025) * 35, 0, 1)
        cortex = cortex * (1 - band) + band * np.where(
            arch < 1, 48, np.where(arch < 1.38, 217, cortex)
        )
        stem = (a / 0.18) ** 2 + ((y + 0.15) / 0.23) ** 2 + ((z + 0.37) / 0.47) ** 2
        cerebellum = (a / 0.58) ** 2 + ((y + 0.4) / 0.39) ** 2 + ((z + 0.42) / 0.30) ** 2
        values = np.where(mask, cortex, skull)
        values = np.where(
            (cerebellum < 1) & (r < 0.89), 137 + 27 * np.sin(111 * w + 6 * folds), values
        )
        values = np.where(stem < 1, 157 + 18 * np.sin(15 * u + 11 * v - 4 * w), values)
        values += (rng.standard_normal(values.shape) * 5 + 6 * np.sin(13 * y + 9 * x)) * (r < 1)
        values = np.where(
            ((x - 0.52) ** 2 + (y - 0.29) ** 2 + (z - 0.02) ** 2) < 0.003, 250, values
        )
        out[:, :, k : k + 8] = np.clip(values, 0, 255)
    affine = np.eye(4)
    affine[:3, 3] = [-84, -104, -84]
    return out, affine
