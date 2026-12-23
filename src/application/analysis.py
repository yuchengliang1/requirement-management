"""G/B3. Independent, read-only window processing for a single EDF and its events."""

from dataclasses import asdict
import numpy as np
from platform_core.electrodes import Trace
from platform_core.models import Problem
from domain.intervals import window
from domain.electrodes import check_settings
from computing.traces import condition, spectrum


class AnalysisCommands:
    @staticmethod
    def inspect_window(s, indices, settings, start, end):
        r = s.recording
        if not r or not indices or settings.montage not in ("raw", "average"):
            raise Problem("需要至少一个有效通道。")
        if settings.montage == "average" and len(indices) < 2:
            raise Problem("平均参考至少需要两个选中通道。")
        if not 8 <= end - start <= round(r.rate * 10) or (end - start) * len(indices) > 2000000:
            raise Problem("窗口需含至少 8 点且至多 10 秒。请缩短窗口或减少通道（总计 200 万点）。")
        check_settings(r, settings)
        raw = window(r, start, end, indices)
        if settings.montage == "average":
            raw = raw - raw.mean(axis=0, keepdims=True)
        values = condition(raw, r.rate, settings)
        return Trace(
            tuple(r.channels[i] for i in indices),
            tuple((i,) for i in indices),
            values,
            start,
            end,
            r.rate,
            settings,
        )

    def compare_epochs(self, s, indices, settings, target, revs):
        if not revs or len(set(revs)) != len(revs) or len(revs) > 64 or target not in indices:
            raise Problem("请勾选 1–64 个不同事件并保留目标通道。")
        r = s.recording
        left, right = round(0.2 * r.rate), round(0.5 * r.rate)
        if left < 1 or right < 1:
            raise Problem("采样率过低。")
        rows = []
        used = []
        skipped = []
        for rev in revs:
            e = next((e for e in s.events if e.rev == rev), None)
            if not e:
                raise Problem("事件版本已变化，请刷新。")
            if e.start < left or e.start + right > r.count:
                skipped.append(rev)
                continue
            t = self.inspect_window(s, indices, settings, e.start - left, e.start + right)
            y = t.values[indices.index(target)]
            rows.append(y - y[:left].mean())
            used.append(rev)
        if not rows:
            raise Problem("所选事件前后均缺少完整的 −200 至 +500 ms 数据，未补零。")
        return np.arange(-left, right) * 1000 / r.rate, np.stack(rows), used, skipped

    def save_analysis(self, s, indices, settings, start, end, target, revs, path):
        self.require(s)
        self.store.verify_assets(s.recording.digest, "")
        if target not in indices:
            raise Problem("目标通道未选中。")
        r = s.recording
        data = dict(
            schemaVersion=1,
            algorithm="window-v1",
            samplingRate=r.rate,
            targetChannel=target + 1,
            channels=[i + 1 for i in indices],
            settings=asdict(settings),
        )
        if revs:
            ms, rows, used, skipped = self.compare_epochs(s, indices, settings, target, revs)
            names = [e.rev for e in s.events]
            data.update(
                eventRefs=[(names.index(k) + 1, s.events[names.index(k)].version) for k in used],
                skipped=len(skipped),
                offsetMs=ms.tolist(),
                averageUv=rows.mean(axis=0).tolist(),
            )
        else:
            t = self.inspect_window(s, indices, settings, start, end)
            y = t.values[indices.index(target)]
            f, p, *_ = spectrum(y, r.rate)
            data.update(
                sampleRange=[start, end],
                peakToPeakUv=float(np.ptp(y)),
                hz=f.tolist(),
                psdUv2PerHz=p.tolist(),
            )
        self.store.publish(path, data)
        return data
