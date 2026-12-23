"""B3/B5/B8. Geometry and revision rules, independent of Qt, storage and signal processing."""

import re
import numpy as np
from platform_core.models import Problem
from platform_core.electrodes import Contact
from .registration import map_point


def audit(user, reason):
    if (
        not user.strip()
        or not reason.strip()
        or len(user) > 40
        or len(reason) > 500
        or not user.isprintable()
    ):
        raise Problem("请填写操作者代号和本次修改或复核理由。")


def metrics(contacts, pitch):
    pts = np.array([p.xyz for p in contacts], float)
    if len(pts) < 2:
        raise Problem("一根电极至少需要两个触点。")
    mid = pts.mean(axis=0)
    _, _, axes = np.linalg.svd(pts - mid, full_matrices=False)
    axis = axes[0]
    if (pts[-1] - pts[0]) @ axis < 0:
        axis = -axis
    t = (pts - mid) @ axis
    residual = np.linalg.norm(pts - (mid + t[:, None] * axis), axis=1)
    gaps = np.linalg.norm(np.diff(pts, axis=0), axis=1)
    return (
        gaps,
        float(residual.max()),
        bool(np.all(np.diff(t) > 0)),
        float(np.max(abs(gaps - pitch))),
    )


def check_shaft(s, lab, a):
    audit(a.operator, a.reason)
    if a.number != len(lab.shafts) + 1 or not re.fullmatch("[A-Z][A-Z0-9_]{0,7}", a.code):
        raise Problem("电极代号需以大写字母开头，最多 8 位。")
    b = s.fusion.get(a.series)
    if not b or b.modality != "CT" or a.digest != b.digest:
        raise Problem("找不到匹配的原始 CT。")
    prev = lab.current(a.code)
    if prev and prev.series != a.series:
        raise Problem("此代号已用于其他 CT，请换用新代号。")
    if a.retired and (not prev or prev.retired or prev.contacts != a.contacts):
        raise Problem("仅能撤回正在使用的电极。")
    if (
        not a.model.strip()
        or len(a.model) > 50
        or not 0.1 <= a.pitch <= 100
        or not 2 <= len(a.contacts) <= 64
    ):
        raise Problem("请核对型号、标称间距和触点数量（2–64）。")
    occupied = {
        p.channel
        for other in lab.live()
        if other.code != a.code and other.series == a.series
        for p in other.contacts
        if p.channel
    }
    for p in a.contacts:
        if (
            len(p.xyz) != 3
            or not np.isfinite(p.xyz).all()
            or (b.volume and b.volume.geometry.index(p.xyz) is None)
        ):
            raise Problem("触点超出 CT 覆盖，无法保存。")
        if p.channel:
            if not s.recording or p.channel not in s.recording.channels:
                raise Problem("映射包含当前 EDF 中不存在的通道。")
            if p.channel in occupied:
                raise Problem("同一份 CT 中的通道不能重复绑定，请核对其他电极。")
            occupied.add(p.channel)
    gaps, _, ordered, _ = metrics(a.contacts, a.pitch)
    if not ordered or min(gaps) < 0.1:
        raise Problem("触点重复或沿主轴回折，请检查顺序、拆分粘连点或调整坐标。")


def leads(shaft, montage):
    if montage not in ("raw", "bipolar", "average"):
        raise Problem("未知的导联方式。")
    valid = {i for i, c in enumerate(shaft.contacts) if c.channel and not c.excluded}
    if montage == "bipolar":
        return tuple((i, i + 1) for i in sorted(valid) if i + 1 in valid)
    if montage == "average" and len(valid) < 2:
        return ()
    return tuple((i,) for i in sorted(valid))


def channel_names(a, pair):
    return tuple(a.contacts[i].channel for i in pair)


def check_settings(r, settings):
    h, l, n = settings.highpass, settings.lowpass, settings.notch
    if not (
        0 <= h < r.rate / 2
        and 0 <= l < r.rate / 2
        and (l == 0 or h < l)
        and n in (0, 50, 60)
        and n < r.rate / 2
    ):
        raise Problem("请核对滤波频率。高通需低于低通，启用的频率需低于采样率的一半。")


def dependencies(s, a, reg, pair):
    if not reg or reg.fixed != "MR0" or reg.moving != a.series or reg.action != "ACCEPT":
        raise Problem("请先核对并采用本 CT 到主 MRI 的配准。")
    if not s.volume or not s.fusion.get(a.series).volume:
        raise Problem("影像原件缺失，请恢复项目。")
    points = tuple(tuple(map_point(reg.matrix, a.contacts[i].xyz).tolist()) for i in pair)
    if any(s.volume.geometry.index(p) is None for p in points):
        raise Problem("所选触点超出主 MRI 视野。")
    return points


def status(s, review):
    a = s.lab.shafts[review.shaft - 1]
    reg = s.fusion.history[review.registration - 1]
    if not s.fusion.get(a.series).volume:
        return "CT 缺失"
    if any(b.action == "REVOKE" and b.previous == reg.number for b in s.fusion.history):
        return "配准已撤销"
    issues = []
    if s.fusion.active("MR0", a.series) != reg:
        issues.append("配准")
    live = s.lab.current(a.code)
    if live != a:
        issues.append("电极或映射")
    if not any(e.rev == review.event for e in s.events):
        issues.append("事件")
    if issues:
        return "待复核 · " + "、".join(issues) + "已更新"
    if any(
        x.number > review.number
        and (x.event, x.shaft, x.registration, x.pair)
        == (review.event, review.shaft, review.registration, review.pair)
        for x in s.lab.reviews
    ):
        return "历史意见"
    return "当前"


def check_review(s, item, event):
    audit(item.operator, item.reason)
    if (
        item.number != len(s.lab.reviews) + 1
        or not 1 <= item.shaft <= len(s.lab.shafts)
        or not 1 <= item.registration <= len(s.fusion.history)
        or not s.recording
        or item.recording != s.recording.digest
        or item.decision not in ("保留", "退回", "待定")
        or event is None
        or (event.rev, event.start, event.end) != (item.event, item.start, item.end)
        or not 0 <= item.first <= item.start < item.end <= item.last <= s.recording.count
        or item.last - item.first > round(s.recording.rate * 10)
    ):
        raise Problem("联合快照的事件、版本或时间范围无效，窗口必须包含整个事件。")
    a = s.lab.shafts[item.shaft - 1]
    reg = s.fusion.history[item.registration - 1]
    check_settings(s.recording, item.settings)
    if (
        a.retired
        or reg.action != "ACCEPT"
        or reg.fixed != "MR0"
        or reg.moving != a.series
        or item.pair not in leads(a, item.settings.montage)
        or (event.channels and channel_names(a, item.pair) != event.channels)
    ):
        raise Problem(
            "事件通道、顺序或配准与当前选择不匹配。请选择对应导联，或在当前导联添加事件。"
        )


def suggest(points, start, end, count, pitch):
    """Only seed a draft. Unmatched slots are never presented as detected contacts."""
    x, y = np.asarray(start, float), np.asarray(end, float)
    if not 2 <= count <= 64 or np.linalg.norm(x - y) < 0.1:
        raise Problem("请先在 CT 中选取不同的首、末位置。")
    grid = np.linspace(x, y, count)
    limit = min(0.45 * pitch, 0.45 * np.linalg.norm(grid[1] - grid[0]))
    out = []
    for q in grid:
        near = [p for p, _ in points if np.linalg.norm(q - p) <= limit]
        out.append(
            (
                Contact(tuple(near[0] if len(near) == 1 else q.tolist())),
                "候选" if len(near) == 1 else ("多点" if near else "插值"),
            )
        )
    return out
