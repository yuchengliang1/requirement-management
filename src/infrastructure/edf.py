"""F3. Read a bounded window of an unbroken, uniform-rate classic EDF."""

import hashlib
from io import BytesIO
from math import isfinite
import numpy as np

from platform_core.models import Recording, Problem
from .nifti import digest

WIDTHS = (16, 80, 8, 8, 8, 8, 8, 80, 8, 32)


def demo_edf(depth=False):
    names = ("Fp1", "Fp2", "F3", "F4", "C3", "C4", "T7", "T8", "P3", "P4", "O1", "O2")
    if depth:
        names = tuple(f"{k}{i:02d}" for k in ("A", "B") for i in range(1, 8))
    n = len(names)

    def field(v, width):
        return str(v).ljust(width).encode("ascii")

    data = b"".join(
        field(v, w)
        for v, w in zip(
            (0, "X", "Synthetic", "01.01.24", "00.00.00", 256 * (1 + n), "", 30, 1, n),
            (8, 80, 80, 8, 8, 8, 44, 8, 8, 4),
        )
    )
    for w, value in zip(WIDTHS, (None, "", "uV", -3276.8, 3276.7, -32768, 32767, "", 1000, "")):
        data += b"".join(field(name if value is None else value, w) for name in names)
    t = np.arange(30000) / 1000
    rng = np.random.default_rng(17)
    # Calibration event E04, independent radial Legendre expansion (orders 1..100).
    # Source (29,-19,35) mm, radius 84 mm. The inverse solver never reads this vector.
    calibration = (
        -27.63474,
        -24.48925,
        -24.74238,
        -8.95052,
        -23.49802,
        60.23614,
        -28.23842,
        -3.70011,
        -18.33965,
        118,
        -20.19144,
        1.54839,
    )
    waves = []
    for i in range(n):
        if depth:
            noise = np.convolve(rng.normal(size=t.size), np.ones(9), mode="same")
            y = (
                6 * np.sin((49 + i) * t + i * 0.7)
                + noise
                + 8 * np.sin(2 * np.pi * 50 * t)
                + 2 * np.sin(12 * t)
            )
            for when, center in [(5.4, 2), (12.55, 3), (20.5, 10), (24.25, 9)]:
                dt = t - when
                y += np.exp(-(((i - center) / 0.82) ** 2)) * (
                    116 * np.exp(-((dt / 0.012) ** 2))
                    - 52 * np.exp(-(((dt - 0.044) / 0.028) ** 2))
                    + 28 * np.sin(2 * np.pi * 78 * dt) * np.exp(-((dt / 0.16) ** 2))
                )
            waves.append(np.rint(10 * y).reshape(30, 1000))
            continue
        y = (
            (6 + 3 * np.cos(7 * t + i)) * np.sin((53 + i) * t + i)
            + 5 * np.sin(19 * t + i)
            + 3 * np.sin(134 * t + i)
        )
        y += np.convolve(rng.normal(size=t.size), np.ones(12), mode="same")
        for at, center in [(12.55, 3), (13.25, 6), (14.55, 1)]:
            s = t - at
            y += (
                65 * np.exp(-((s / 0.012) ** 2)) - 32 * np.exp(-(((s - 0.035) / 0.027) ** 2))
            ) * np.exp(-(((i - center) / 2) ** 2))
        s = t - 20.5
        y *= 1 - 0.96 * np.exp(-((s / 0.28) ** 8))
        y += calibration[i] * (
            np.exp(-((s / 0.012) ** 2)) - 0.24 * np.exp(-(((s - 0.035) / 0.014) ** 2))
        )
        waves.append(np.rint(10 * y).reshape(30, 1000))
    return data + np.stack(waves, axis=1).astype("<i2").tobytes()


def _describe(f, size):
    h = f.read(256)
    if len(h) != 256 or h[:8].strip() != b"0":
        raise Problem("需要完整的经典 16 位 EDF。")
    if h[192:236].strip().upper().startswith(b"EDF+"):
        raise Problem("暂不支持 EDF+ 和多段记录，请提供单段连续的经典 EDF。")
    n = int(h[252:256])
    offset = int(h[184:192])
    records = int(h[236:244])
    duration = float(h[244:252])
    if not (1 <= n <= 256 and offset == 256 * (n + 1) and records > 0 and 0 < duration <= 60):
        raise Problem("EDF 通道数、记录数、时长或头长度不受支持。")

    def column(width):
        return tuple(f.read(width).strip().decode("ascii") for _ in range(n))

    names, _, units, p0, p1, d0, d1, _, samples, _ = map(column, WIDTHS)
    if (
        any(not s or not s.isprintable() or s == "EDF Annotations" for s in names)
        or len(set(names)) != n
    ):
        raise Problem("通道名称为空、重复或含 EDF+ 注释通道。")
    if len(set(map(int, samples))) != 1:
        raise Problem("各通道采样率不同，本版不自动重采样。")
    block = int(samples[0])
    if not (
        1 <= block / duration <= 8192
        and 1 <= block * records < 2**31
        and size == offset + 2 * n * records * block
    ):
        raise Problem("EDF 采样率、总点数超限或记录长度与文件不符。")
    scale, bias = [], []
    for unit, a, b, c, d in zip(units, p0, p1, d0, d1):
        factor = {"uV": 1, "mV": 1000, "V": 1000000}.get(unit)
        if factor is None:
            raise Problem("信号单位未知。仅支持 uV、mV 和 V。")
        a, b, c, d = float(a) * factor, float(b) * factor, int(c), int(d)
        if not (
            -32768 <= c < d <= 32767
            and isfinite(a)
            and isfinite(b)
            and a != b
            and max(abs(a), abs(b)) < 1e15
        ):
            raise Problem("信号标定范围无效。")
        scale.append((b - a) / (d - c))
        bias.append(a - c * scale[-1])
    return names, block, duration, records, offset, np.array(scale), np.array(bias)


class EdfReader:
    def depth(self):
        return self.read(None, depth=True)

    def read(self, path, synthetic=False, depth=False):
        try:
            data = demo_edf(depth) if path is None else None
            if data is None:
                if (
                    path.suffix.lower() != ".edf"
                    or path.is_symlink()
                    or not path.is_file()
                    or path.stat().st_size > 8 * 1024**3
                ):
                    raise Problem("请选择 8 GiB 以内的本地 .edf 文件。")
                stamp = (path.stat().st_size, path.stat().st_mtime_ns)
                size = stamp[0]
                fingerprint = digest(path)
            else:
                size = len(data)
                fingerprint = hashlib.sha256(data).hexdigest()

            def stream():
                if data is not None:
                    return BytesIO(data)
                if path.is_symlink() or stamp != (path.stat().st_size, path.stat().st_mtime_ns):
                    raise Problem("项目中的信号已变动，请重新打开并核对。")
                return path.open("rb")

            with stream() as f:
                names, block, duration, records, offset, scale, bias = _describe(f, size)
        except (OSError, ValueError, OverflowError) as exc:
            raise Problem("无法解析 EDF。请检查头字段、权限和文件完整性。") from exc

        def read(start, end, channels):
            if not (
                0 <= start < end <= records * block and (end - start) * len(channels) <= 2_000_000
            ):
                raise Problem("信号读取范围无效或窗口过大。")
            out = np.empty((len(channels), end - start))
            with stream() as source:
                for rec in range(start // block, (end - 1) // block + 1):
                    lo, hi = max(rec * block, start), min((rec + 1) * block, end)
                    for row, i in enumerate(channels):
                        source.seek(
                            offset + 2 * ((rec * len(names) + i) * block + lo - rec * block)
                        )
                        raw = np.frombuffer(source.read(2 * (hi - lo)), dtype="<i2")
                        if len(raw) != hi - lo:
                            raise Problem("记录中断，无法读取完整窗口。")
                        out[row, lo - start : hi - start] = raw * scale[i] + bias[i]
            out.flags.writeable = False
            return out

        return Recording(
            names,
            block / duration,
            records * block,
            fingerprint,
            synthetic or data is not None,
            read,
        )
