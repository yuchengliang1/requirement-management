"""E. Bounded, reproducible analysis of an EEG inspection window. No event writes."""

import numpy as np
from platform_core.models import Problem


def condition(y, rate, settings):
    if not np.isfinite(y).all():
        raise Problem("信号中出现非有限值。")
    if not (settings.highpass or settings.lowpass or settings.notch):
        return y
    if y.shape[1] < 8:
        raise Problem("信号太短，不能滤波。")
    pad = min(y.shape[1] - 1, round(rate))
    a = np.pad(y, ((0, 0), (pad, pad)), mode="reflect")
    freq = np.fft.rfftfreq(a.shape[1], 1 / rate)
    weight = np.ones_like(freq)
    if settings.highpass:
        weight[0] = 0
        weight[1:] /= np.sqrt(1 + (settings.highpass / freq[1:]) ** 8)
    if settings.lowpass:
        weight /= np.sqrt(1 + (freq / settings.lowpass) ** 8)
    if settings.notch:
        weight *= 1 - np.exp(-0.5 * ((freq - settings.notch) / 1.0) ** 2)
    return np.fft.irfft(np.fft.rfft(a, axis=1) * weight, n=a.shape[1], axis=1)[:, pad:-pad]


def spectrum(y, rate):
    n = len(y)
    if n < 8:
        raise Problem("窗口太短，不能分析。")
    taper = np.hanning(n)
    f = np.fft.rfftfreq(n, 1 / rate)
    power = abs(np.fft.rfft((y - y.mean()) * taper)) ** 2 / (rate * (taper @ taper))
    power[1 : (-1 if n % 2 == 0 else None)] *= 2
    size = min(n, max(8, round(rate * 0.25)))
    step = max(1, size // 8)
    windows = np.lib.stride_tricks.sliding_window_view(y, size)[::step]
    short = np.hanning(size)
    spec = np.abs(np.fft.rfft((windows - windows.mean(axis=1, keepdims=True)) * short, axis=1)) ** 2
    freq = np.fft.rfftfreq(size, 1 / rate)
    return (
        f,
        power,
        freq,
        10 * np.log10(np.maximum(spec / (rate * (short @ short)), 1e-14)),
        size,
        step,
    )


def peaks(y, rate, threshold):
    # Robust absolute amplitude outliers, not a diagnostic classifier.
    dev = abs(y - np.median(y))
    floor = max(1e-8, 1.4826 * np.median(dev))
    loc = (
        np.where(
            (dev[1:-1] >= threshold * floor) & (dev[1:-1] > dev[:-2]) & (dev[1:-1] >= dev[2:])
        )[0]
        + 1
    )
    keep = []
    for k in loc[np.argsort(-dev[loc])]:
        if all(abs(k - j) >= max(1, round(rate * 0.15)) for j in keep):
            keep.append(int(k))
            if len(keep) == 50:
                break
    return [(i, float(dev[i] / floor)) for i in sorted(keep)]
