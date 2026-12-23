"""B2. No implicit identity registration between two RAS frames."""

import numpy as np
from platform_core.models import Problem


def matrix(t):
    try:
        a = np.asarray(t, float)
        r = a[:3, :3]
        if (
            a.shape == (4, 4)
            and np.isfinite(a).all()
            and np.allclose(a[3], [0, 0, 0, 1], atol=1e-8, rtol=0)
            and np.allclose(r.T @ r, np.eye(3), atol=1e-6, rtol=0)
            and abs(np.linalg.det(r) - 1) < 1e-6
        ):
            return a.copy()
    except (TypeError, ValueError, IndexError):
        pass
    raise Problem("刚性变换无效，不能包含缩放、镜像或非有限坐标。")


def packed(t):
    return tuple(map(tuple, matrix(t).tolist()))


def map_point(t, p):
    a = matrix(t)
    return a[:3, :3] @ p + a[:3, 3]


def center(g):
    return g.world((np.array(g.shape) - 1) / 2)


def adjust(base, origin, values):
    tx, ty, tz, rx, ry, rz = values
    x, y, z = np.deg2rad([rx, ry, rz])
    sx, sy, sz = np.sin([x, y, z])
    cx, cy, cz = np.cos([x, y, z])
    r = (
        np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
        @ np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
        @ np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    )
    delta = np.eye(4)
    delta[:3, :3] = r
    delta[:3, 3] = origin - r @ origin + [tx, ty, tz]
    return delta @ matrix(base)


def check_overlap(fixed, moving, t):
    # Separating axis test on both physical voxel parallelepipeds, including oblique data.
    a = fixed.affine[:3, :3] * np.array(fixed.shape) / 2
    b = (matrix(t) @ moving.affine)[:3, :3] * np.array(moving.shape) / 2
    d = map_point(t, center(moving)) - center(fixed)
    axes = np.vstack((a.T, b.T))
    for i, v in enumerate(axes):
        for w in axes[i + 1 :]:
            n = np.cross(v, w)
            if np.linalg.norm(n) > 1e-10 and abs(n @ d) >= np.abs(axes @ n).sum() - 1e-10:
                raise Problem("两份影像没有有效重叠，请调整初始姿态。")


def landmark_pose(pairs):
    samples = [(p, q) for role, p, q in pairs if role == "fit"]
    if len(samples) < 3:
        raise Problem("请分别在两份原图中记录至少三对不共线的求解点。")
    x, y = (np.array(k, dtype=float) for k in zip(*samples))
    a, b = x.mean(axis=0), y.mean(axis=0)
    u, s, v = np.linalg.svd((x - a).T @ (y - b))
    if s[1] < 1e-6 * max(s[0], 1.0):
        raise Problem("求解点重复或接近共线，无法确定可靠旋转。")
    r = v.T @ np.diag([1.0, 1.0, np.sign(np.linalg.det(v.T @ u.T))]) @ u.T
    t = np.eye(4)
    t[:3, :3] = r
    t[:3, 3] = b - r @ a
    return matrix(t)


def distances(t, pairs):
    return [float(np.linalg.norm(map_point(t, p) - q)) for kind, p, q in pairs if kind == "check"]


def validate_record(fusion, e):
    fixed, moving = fusion.get(e.fixed), fusion.get(e.moving)
    if (
        not fixed
        or not moving
        or fixed.key == moving.key
        or fixed.modality != "MRI"
        or (fixed.digest, moving.digest) != (e.fixed_sha, e.moving_sha)
        or e.action not in ("DRAFT", "ACCEPT", "REJECT", "REVOKE", "FREEZE")
    ):
        raise Problem("配准的输入版本或操作不合法。")
    matrix(e.matrix)
    matrix(e.initial)
    for kind, p, q in e.landmarks:
        if (
            kind not in ("fit", "check")
            or (moving.volume and moving.volume.geometry.index(p) is None)
            or (fixed.volume and fixed.volume.geometry.index(q) is None)
        ):
            raise Problem("标志点超出原图范围。")
    if e.action in ("ACCEPT", "FREEZE") and fixed.volume and moving.volume:
        check_overlap(fixed.volume.geometry, moving.volume.geometry, e.matrix)
        if e.checks != (True, True, True) or not e.note.strip() or not e.author.strip():
            raise Problem("请核对方向、覆盖、关键区域并填写适用范围和复核人。")
    if fixed.volume and (
        len(e.view.index) != 3
        or not all(
            type(i) is int and 0 <= i < n for i, n in zip(e.view.index, fixed.volume.geometry.shape)
        )
    ):
        raise Problem("核对位置超出参考影像。")
    if (
        not 0 <= e.view.alpha <= 100
        or e.view.mode not in ("融合", "棋盘格", "参考", "移动")
        or e.view.plane not in (0, 1, 2)
    ):
        raise Problem("显示设置不合法。")
    for levels in (e.view.fixed_levels, e.view.moving_levels):
        if levels and (len(levels) != 2 or levels[0] <= 0 or not np.isfinite(levels).all()):
            raise Problem("影像显示范围无效。")
