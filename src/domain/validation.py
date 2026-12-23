"""B1/B2. No UI, parser, filesystem or storage dependencies."""

from itertools import product
from math import prod
import re

import numpy as np

from platform_core.models import Geometry, Header, Problem, Project


def check_project(project: Project):
    for value in (project.code, project.subject, project.exam):
        if not isinstance(value, str) or not re.fullmatch(r"[\w-]{1,40}", value):
            raise Problem("代号限 1–40 个字母、数字、汉字、下划线或短横线。")
    if project.code.upper() in {"CON", "PRN", "AUX", "NUL"} or re.fullmatch(
        r"(COM|LPT)\d", project.code, re.I
    ):
        raise Problem("项目代号与系统保留名称冲突，请换一个代号。")


def check_binding(project: Project, subject: str, exam: str):
    if (subject, exam) != (project.subject, project.exam):
        raise Problem("受试者或检查代号与当前项目不一致，导入已阻止。")


def check_header(header: Header) -> Geometry:
    shape = header.shape
    if len(shape) != 3 or min(shape) < 2:
        raise Problem("仅支持单个三维体数据。请先分离时间序列或选择其他文件。")
    if max(shape) > 1024 or prod(shape) > 64 * 1024**2:
        raise Problem("影像超过本版容量上限（单轴 1024、总体素数 64 Mi）。")
    if np.dtype(header.dtype).kind not in "iuf":
        raise Problem("需要实数灰度图像，暂不支持彩色、复数或向量数据。")
    if header.unit != "mm":
        raise Problem("无法确认空间单位为毫米。请核对影像来源，禁止猜测单位。")
    maps = [a for a in (header.sform, header.qform) if a is not None]
    if not maps:
        raise Problem("影像没有已声明的 qform 或 sform，无法确认方向。")
    for a in maps:
        if (
            a.shape != (4, 4)
            or not np.isfinite(a).all()
            or not np.allclose(a[3], [0, 0, 0, 1])
            or np.linalg.cond(a[:3, :3]) > 1e6
            or np.min(np.linalg.norm(a[:3, :3], axis=0)) < 1e-6
        ):
            raise Problem("空间变换无效或不可逆，已停止导入。")
    if len(maps) == 2:
        corners = np.array([(*p, 1) for p in product(*[(0, n - 1) for n in shape])])
        error = corners @ (maps[0] - maps[1]).T
        if np.linalg.norm(error, axis=1).max() > 0.1:
            raise Problem("方向或位置冲突。qform 与 sform 的角点偏差超过 0.1 mm，请核对来源。")
    affine = maps[0].copy()
    inverse = np.linalg.inv(affine)
    affine.flags.writeable = inverse.flags.writeable = False
    return Geometry(shape, affine, inverse)
