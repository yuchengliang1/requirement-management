"""E. Discrete single free-orientation dipole fit on scalp EEG (research only)."""

import numpy as np
from platform_core.models import Problem
from platform_core.review import DipoleFit


def sphere_gain(sensors, sources, center, radius):
    """Insulating homogeneous ball, surface potential, common scale omitted.

    Gradient wrt s of 2/|u-s| - log(1 - u.s + |u-s|), u on the unit sphere.
    The scale cancels in free moment fitting. No physical moment is reported.
    """
    u = sensors - center
    u = u / np.linalg.norm(u, axis=1, keepdims=True)
    s = ((sources - center) / radius)[:, None, :]
    delta = u - s
    d = np.linalg.norm(delta, axis=2, keepdims=True)
    return 2 * delta / d**3 + (u + delta / d) / (1 - (u * s).sum(axis=2, keepdims=True) + d)


def fit_dipole(model, data, start, rate, recording, volume):
    """Baseline and average reference in sensor space. SVD projection per site."""
    nbase = max(1, round(rate * 0.1))
    if not np.isfinite(data).all() or data.shape[1] <= nbase:
        raise Problem("脑电区间不完整或包含非有限值。")
    y = data[:, nbase:] - data[:, :nbase].mean(axis=1, keepdims=True)
    if np.any(np.ptp(data, axis=1) < 1e-9):
        raise Problem("存在恒定通道，请检查信号并在模型中剔除坏道。")
    y -= y.mean(axis=0, keepdims=True)
    gfp = np.sqrt((y * y).mean(axis=0))
    k = int(gfp.argmax())
    half = round(0.002 * rate)
    left, right = max(k - half, 0), min(y.shape[1], k + half + 1)
    observed = y[:, left:right].mean(axis=1)
    power = float(observed @ observed)
    if power < 1e-14 or not np.isfinite(power):
        raise Problem("平均参考后没有可拟合的空间电位差。")
    sites = model.sites
    scores = np.empty(len(sites))
    best, best_y, winner = -1.0, None, 0
    for i in range(0, len(sites), 256):
        block = slice(i, i + 256)
        lead = (
            sphere_gain(model.sensors, sites[block], model.center, model.radius)
            if model.gain is None
            else model.gain[block]
        )
        lead = lead - lead.mean(axis=1, keepdims=True)
        try:
            u, singular, _ = np.linalg.svd(lead, full_matrices=False)
        except np.linalg.LinAlgError as exc:
            raise Problem("无法分解导联场，请检查正向模型。") from exc
        if np.any(singular[:, 2] <= 1e-7 * singular[:, 0]):
            raise Problem("正向模型中存在秩不足的位置，需提供三个独立方向的导联场。")
        moment = np.einsum("nci,c->ni", u, observed)
        predicted = np.einsum("nci,ni->nc", u, moment)
        score = np.clip(1 - ((observed - predicted) ** 2).sum(axis=1) / power, 0, 1)
        scores[block] = score
        j = int(score.argmax())
        if score[j] > best:
            best, best_y, winner = float(score[j]), predicted[j].copy(), i + j
    xyz = sites[winner]
    distances = np.linalg.norm(sites - xyz, axis=1)
    if not np.any(distances >= 20):
        raise Problem("搜索空间过小，无法对照相距至少 20 mm 的其他候选。")
    distant = float(scores[distances >= 20].max())
    if best_y is None or not np.isfinite(scores).all() or best - distant < 1e-10:
        raise Problem("模型无法区分多个位置，未生成定位。请检查电极分布、波形和导联场。")
    edge = bool(model.gain is None and np.linalg.norm(xyz - model.center) > 0.72 * model.radius - 4)
    fit = DipoleFit(
        "ecd-gfp-v1",
        model.kind,
        model.fingerprint,
        recording,
        volume,
        model.names,
        start - nbase,
        start + k,
        start + left,
        start + right,
        float(gfp[k]),
        best,
        distant,
        len(sites),
        edge,
        tuple(observed.tolist()),
        tuple(best_y.tolist()),
    )
    return tuple(xyz.tolist()), fit
