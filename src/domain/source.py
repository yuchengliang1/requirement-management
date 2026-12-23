"""B6. Research scalp EEG forward model contract, in primary MRI world space."""

from dataclasses import dataclass
import hashlib
import json
import numpy as np
from platform_core.models import Problem

DEMO_NAMES = ("Fp1", "Fp2", "F3", "F4", "C3", "C4", "T7", "T8", "P3", "P4", "O1", "O2")


@dataclass(frozen=True, eq=False)
class Forward:
    kind: str
    fingerprint: str
    names: tuple[str, ...]
    sensors: np.ndarray
    sites: np.ndarray
    center: np.ndarray | None
    radius: float
    gain: np.ndarray | None


def template(session):
    r, v = session.recording, session.volume
    if not r or not v:
        raise Problem("脑源估计需要头皮 EEG 和主参考 MRI。")
    return dict(
        schema="image-lead/eeg-forward-1",
        recordingSHA256=r.digest,
        volumeSHA256=v.digest,
        frame="RAS-A",
        unit="mm",
        modality="scalp-EEG",
        montage="common-reference",
        channels=list(r.channels),
        electrodesMm=[[None, None, None] for _ in r.channels],
        kind="sphere",
        centerMm=[None, None, None],
        radiusMm=None,
    )


def demonstration(session):
    doc = template(session)
    if (
        not session.recording.synthetic
        or not session.volume.synthetic
        or session.recording.channels != DEMO_NAMES
    ):
        raise Problem("外部信号必须提供匹配的研究模型，禁止套用合成电极。")
    directions = np.array(
        [
            [-0.35, 0.91, 0.24],
            [0.35, 0.91, 0.24],
            [-0.5, 0.52, 0.7],
            [0.5, 0.52, 0.7],
            [-0.69, 0, 0.72],
            [0.69, 0, 0.72],
            [-0.99, 0, 0.1],
            [0.99, 0, 0.1],
            [-0.52, -0.55, 0.65],
            [0.52, -0.55, 0.65],
            [-0.35, -0.91, 0.21],
            [0.35, -0.91, 0.21],
        ]
    )
    sensors = directions / np.linalg.norm(directions, axis=1, keepdims=True) * 84.0
    doc.update(electrodesMm=sensors.round(6).tolist(), centerMm=[0, 0, 0], radiusMm=84)
    return doc


def numeric(data, shape):
    a = np.asarray(data)
    if (
        a.dtype.kind not in "iuf"
        or a.shape != shape
        or not np.isfinite(a).all()
        or np.max(np.abs(a.astype(float))) > 1e12
    ):
        raise Problem("模型数值、单位或矩阵形状错误，请补齐模板并检查有限性。")
    return a.astype(float)


def forward(session, doc):
    try:
        return validate(session, doc)
    except (
        AttributeError,
        KeyError,
        ValueError,
        IndexError,
        TypeError,
        OverflowError,
        np.linalg.LinAlgError,
    ) as exc:
        raise Problem("脑源模型格式错误，请使用本项目生成的 JSON 模板。") from exc


def validate(session, doc):
    required = template(session)
    if any(
        doc.get(k) != required[k]
        for k in (
            "schema",
            "recordingSHA256",
            "volumeSHA256",
            "frame",
            "unit",
            "modality",
            "montage",
        )
    ):
        raise Problem(
            "模型与 EEG、MRI、参考方式或坐标系不一致。仅支持主 MRI 空间的共参考头皮 EEG。"
        )
    if not isinstance(doc["channels"], list):
        raise Problem("通道名称必须为列表。")
    names = tuple(doc["channels"])
    n = len(names)
    if (
        not 8 <= n <= 256
        or len(set(names)) != n
        or any(c not in session.recording.channels for c in names)
    ):
        raise Problem("请提供至少 8 个不同的有效头皮 EEG 通道，并与 EDF 名称逐一匹配。")
    sensors = numeric(doc["electrodesMm"], (n, 3))
    if np.linalg.matrix_rank(sensors - sensors.mean(axis=0)) < 3 or np.any(
        np.linalg.norm(sensors[:, None] - sensors[None, :], axis=2) + np.eye(n) < 0.1
    ):
        raise Problem("电极坐标重复或共面，无法确定空间位置。")
    kind = doc["kind"]
    if kind == "sphere":
        if set(doc) != set(required):
            raise Problem("球模型字段不完整或含额外字段。")
        c = numeric(doc["centerMm"], (3,))
        radius = float(numeric(doc["radiusMm"], ()))
        if (
            not 40 <= radius <= 140
            or np.max(abs(np.linalg.norm(sensors - c, axis=1) / radius - 1)) > 0.15
        ):
            raise Problem("球模型半径或电极位置不匹配。请检查毫米单位、球心和配准。")
        span = int(0.72 * radius / 4)
        axis = 4 * np.arange(-span, span + 1)
        grid = np.stack(np.meshgrid(axis, axis, axis, indexing="ij"), axis=-1).reshape(-1, 3)
        sites = c + grid[np.linalg.norm(grid, axis=1) <= 0.72 * radius]
        gain = None
    elif kind == "leadfield":
        if set(doc) != (set(required) - {"centerMm", "radiusMm"}) | {"sourcesMm", "gain"}:
            raise Problem("导联场模型需使用 sourcesMm 与 gain 取代球参数。")
        c, radius = None, 0.0
        count = len(doc["sourcesMm"])
        if not 8 <= count <= 50000 or count * n * 3 > 2400000:
            raise Problem("导联场需含 8 至 50000 个位置且不超过 240 万个系数。")
        sites = numeric(doc["sourcesMm"], (count, 3))
        if len(np.unique(sites, axis=0)) != count:
            raise Problem("导联场位置不能重复。")
        gain = numeric(doc["gain"], (count, n, 3))
    else:
        raise Problem("请选择 sphere 或 leadfield 研究模型。")
    geo = session.volume.geometry
    ijk = sites @ geo.inverse[:3, :3].T + geo.inverse[:3, 3]
    if np.any((ijk < -0.5) | (ijk >= np.array(geo.shape) - 0.5)):
        raise Problem("源空间超出主 MRI，请检查空间、方向、单位和影像覆盖。")
    fingerprint = hashlib.sha256(
        json.dumps(doc, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
    ).hexdigest()
    return Forward(kind, fingerprint, names, sensors, sites, c, radius, gain)
