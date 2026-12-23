"""G. Serialized editing, signal derivation, evidence replay and portable reports."""

from dataclasses import asdict, replace
from datetime import datetime, timezone
from uuid import uuid4
import numpy as np
from platform_core.models import Problem, Project
from platform_core.electrodes import Shaft, Contact, Evidence, Trace, Settings, Lab
from platform_core.fusion import Display, Marker
from domain.electrodes import (
    audit,
    check_shaft,
    check_review,
    leads,
    channel_names,
    dependencies,
    check_settings,
    status,
    metrics,
    suggest,
)
from domain.intervals import window
from computing.traces import condition, peaks, spectrum


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class LabCommands:
    def detect(self, b, count, pitch, threshold, anchors=()):
        hits = self.candidates(b.volume, threshold)
        if anchors:
            return [suggest(hits, *anchors, count, pitch)]
        if len(hits) > 120:
            raise Problem("候选较多，请先指定首末点或提高阈值。")
        if len(hits) < 2:
            raise Problem("没有足够的高亮点，可选择首末点手工建模。")
        points = np.array([q for q, n in hits])
        length = (count - 1) * pitch
        options = []
        for j, y in enumerate(points):
            for x in points[:j]:
                error = abs(np.linalg.norm(y - x) - length)
                if error > max(0.45 * pitch, 0.05 * length):
                    continue
                grid = np.linspace(x, y, count)
                d = np.linalg.norm(grid[:, None, :] - points, axis=2)
                nearest = d.min(axis=1)
                matched = nearest <= pitch * 0.45
                if matched.sum() < max(2, count * 0.6):
                    continue
                options.append(
                    (int(count - matched.sum()), float(nearest.sum() + error), j, tuple(x))
                )
        keep = []
        for missed, loss, j, x in sorted(options)[:12]:
            keep.append(suggest(hits, x, points[j], count, pitch))
        if not keep:
            raise Problem("未找到满足间距和数量的候选，请核对设置或手动选择首末点。")
        return keep

    shaft_metrics = staticmethod(metrics)
    suggest_contacts = staticmethod(suggest)
    pairs = staticmethod(leads)
    trace_channels = staticmethod(channel_names)
    joint_status = staticmethod(status)
    frequency = staticmethod(spectrum)
    outliers = staticmethod(peaks)
    joint_points = staticmethod(dependencies)

    def restore_lab(self, store, s):
        shafts, items = store.load_lab()
        lab = Lab()
        for a in shafts:
            check_shaft(s, lab, a)
            lab = replace(lab, shafts=lab.shafts + (a,))
        for review, e in items:
            check_review(replace(s, lab=lab), review, e)
            lab = replace(lab, reviews=lab.reviews + (review,))
        return replace(s, lab=lab)

    @staticmethod
    def preview_shaft(s, code, key, model, pitch, contacts, user, reason, prior=0, retire=False):
        code = code.strip().upper()
        b = s.fusion.get(key)
        if not b or not b.volume:
            raise Problem("请先加载 CT。")
        prev = s.lab.current(code)
        if (prev.number if prev else 0) != prior:
            raise Problem("电极代号已占用或版本已改变，请重新选择。")
        a = Shaft(
            len(s.lab.shafts) + 1,
            code,
            key,
            b.digest,
            model.strip(),
            float(pitch),
            tuple(contacts),
            user,
            reason,
            stamp(),
            retire,
        )
        check_shaft(s, s.lab, a)
        if any(p.channel for p in contacts):
            if s.recording.synthetic and s.recording.channels[0] == "Fp1":
                raise Problem("请使用电极示例测试颅内映射，不能把头皮示例通道当成颅内信号。")
            for e in s.events:
                if any(
                    p.fit and set(p.fit.channels).intersection(x.channel for x in contacts)
                    for p in e.direct
                ):
                    raise Problem("通道已用于头皮脑源计算，请核对记录类型。")
        return a

    def save_shaft(self, s, code, key, model, pitch, contacts, user, reason, prior=0, retire=False):
        self.fusion_session(s)
        a = self.preview_shaft(s, code, key, model, pitch, contacts, user, reason, prior, retire)
        b = s.fusion.get(key)
        if any(p.channel for p in a.contacts):
            self.store.verify_assets(s.recording.digest, "")
        self.store.verify_series(b)
        self.store.append_shaft(a)
        self.current = replace(s, lab=replace(s.lab, shafts=s.lab.shafts + (a,)))
        return self.current, a

    def import_map(self, s, path, code, count):
        self.fusion_session(s)
        data = self.store.channel_map(path)
        keys = [f"{code}{i+1:02d}" for i in range(count)]
        if (
            not s.recording
            or set(data) != set(keys)
            or not set(data.values()) <= set(s.recording.channels)
        ):
            raise Problem("需提供这一根电极的全部触点及对应 EDF 通道，名称必须完全匹配。")
        return tuple(data[k] for k in keys)

    def marker_log(self, s):
        self.fusion_session(s)
        return self.store.marker_history()

    def change_marker(self, s, old, xyz, name, channel, user, reason, remove=False):
        self.fusion_session(s)
        audit(user, reason)
        if old not in s.fusion.markers:
            raise Problem("原标记已变化。")
        layer = s.fusion.get(old.series)
        if not layer or not layer.volume:
            raise Problem("原图缺失。")
        new = None
        if not remove:
            if (
                not name.strip()
                or not name.isprintable()
                or len(name) > 32
                or len(xyz) != 3
                or layer.volume.geometry.index(xyz) is None
                or any(
                    m != old and m.series == old.series and m.name == name for m in s.fusion.markers
                )
                or (channel and (not s.recording or channel not in s.recording.channels))
            ):
                raise Problem("请核对唯一代号、原图坐标与通道。")
            new = Marker(old.series, name, tuple(xyz), channel)
            if new == old:
                raise Problem("标记没有变化。")
        self.store.verify_series(layer)
        self.store.revise_marker(old, new, user, reason, stamp())
        marks = tuple(new if p == old else p for p in s.fusion.markers if p != old or new)
        self.current = replace(s, fusion=replace(s.fusion, markers=marks))
        return self.current

    @staticmethod
    def read_traces(s, a, settings, first, last):
        r = s.recording
        if not r or a not in s.lab.shafts or a.retired:
            raise Problem("需要电极修订和 EEG 记录。")
        check_settings(r, settings)
        pairs = leads(a, settings.montage)
        if not pairs:
            raise Problem("无可用导联，请检查相邻触点、通道和排除项。")
        indices = sorted({i for pair in pairs for i in pair})
        if last - first > round(r.rate * 10) or last - first < 8:
            raise Problem("请选择至少 8 个采样点、至多 10 秒的窗口。")
        channels = [r.channels.index(a.contacts[i].channel) for i in indices]
        raw = np.vstack(
            [
                window(r, first, last, tuple(channels[j : j + 16]))
                for j in range(0, len(channels), 16)
            ]
        )
        if settings.montage == "average":
            raw = raw - raw.mean(axis=0, keepdims=True)
        by_index = dict(zip(indices, raw))
        y = np.stack(
            [by_index[p[0]] - by_index[p[1]] if len(p) > 1 else by_index[p[0]] for p in pairs]
        )
        values = condition(y, r.rate, settings)
        names = tuple("−".join(a.name(i) for i in p) for p in pairs)
        return Trace(names, pairs, values, first, last, r.rate, settings)

    def freeze_joint(self, s, a, event, pair, settings, first, last, user, reason, decision):
        self.require(s)
        if event not in s.events or a != s.lab.current(a.code) or a.retired:
            raise Problem("请选择当前事件和电极版本。")
        reg = s.fusion.active("MR0", a.series)
        if pair not in leads(a, settings.montage):
            raise Problem("请重新选择有效导联。")
        dependencies(s, a, reg, pair)
        item = Evidence(
            len(s.lab.reviews) + 1,
            a.number,
            reg.number,
            s.recording.digest,
            event.rev,
            event.start,
            event.end,
            first,
            last,
            settings,
            pair,
            user,
            reason,
            decision,
            stamp(),
        )
        check_review(s, item, event)
        self.store.verify_series(s.fusion.get(a.series))
        self.store.verify_assets(s.recording.digest, s.volume.digest)
        self.read_traces(s, a, settings, first, last)
        self.store.append_joint(item)
        self.current = replace(s, lab=replace(s.lab, reviews=s.lab.reviews + (item,)))
        return self.current, item

    def replay_joint(self, s, item):
        self.require(s)
        if item not in s.lab.reviews:
            raise Problem("不属于当前项目。")
        state = status(s, item)
        if state in ("CT 缺失", "配准已撤销"):
            raise Problem(state + "，已阻止空间重放和导出。")
        a = s.lab.shafts[item.shaft - 1]
        reg = s.fusion.history[item.registration - 1]
        self.store.verify_series(s.fusion.get(a.series))
        self.store.verify_assets(s.recording.digest, s.volume.digest)
        pts = dependencies(s, a, reg, item.pair)
        trace = self.read_traces(s, a, item.settings, item.first, item.last)
        return state, a, reg, pts, trace

    def export_joint(self, s, item, path):
        state, a, reg, pts, trace = self.replay_joint(s, item)
        if item.decision == "待定":
            raise Problem("待定意见仅保留在项目内。")
        data = dict(
            schemaVersion=1,
            snapshot=item.number,
            historical=state != "当前",
            status=state,
            decision=item.decision,
            shaftRevision=a.number,
            registration=reg.number,
            eventRevision=int(item.event.rsplit("@", 1)[1]),
            sampleRange=[item.start, item.end],
            window=[item.first, item.last],
            rateHz=trace.rate,
            settings=asdict(item.settings),
            channels=[s.recording.channels.index(a.contacts[i].channel) + 1 for i in item.pair],
            contacts=[i + 1 for i in item.pair],
            ctMm=[a.contacts[i].xyz for i in item.pair],
            mriMm=pts,
            frame="RAS+ mm",
            matrix=reg.matrix,
        )
        if path.suffix.lower() == ".html":
            self.store.report(path, report_html(data, trace.values[trace.pairs.index(item.pair)]))
        else:
            self.store.publish(path, data)
        return data

    def depth_example(self, parent, models=False):
        g = type(self)(self.factory, self.reader, self.signals)
        project = Project("DEP-" + uuid4().hex[:8], "SYNTH", "EXAM-A")
        try:
            g.create(parent, project)
            g.confirm(g.inspect(None), project.subject, project.exam)
            s = g.confirm_signal(g.inspect_signal(None, True), project.subject, project.exam)
            s = g.confirm_series(
                g.inspect_series(s, None, "CT"), project.subject, "CT-02", "CT-01", "植入后"
            )
            b = s.fusion.series[-1]
            transform = g.move_matrix(np.eye(4), np.zeros(3), (9, -6, 4, 1, -2, 4))
            s = g.record(
                s,
                "MR0",
                b.key,
                "ACCEPT",
                transform,
                "合成体模已知变换",
                Display(s.cursor),
                "DEMO",
                "仅用于合成练习",
                (True, True, True),
            )
            hits = [xyz for xyz, n in g.candidates(b.volume, 2500) if n >= 50]
            for code, sign in (("A", 1), ("B", -1)):
                pts = sorted([p for p in hits if sign * p[0] > 0], key=lambda p: abs(p[0]))
                if len(pts) != 7:
                    raise Problem("合成体模触点校验失败。")
                s, a = g.save_shaft(
                    s,
                    code,
                    b.key,
                    "DEMO-7",
                    8,
                    [Contact(p, f"{code}{i+1:02d}") for i, p in enumerate(pts)],
                    "DEMO",
                    "合成电极映射",
                )
            s, item = g.freeze_joint(
                s,
                s.lab.shafts[0],
                s.events[0],
                (2, 3),
                Settings("bipolar", 1, 120, 50),
                4400,
                6400,
                "DEMO",
                "仅用于测试历史快照",
                "保留",
            )
            if models:
                s = g.example_regions(s)
        except Exception:
            g.close()
            raise
        self._switch(g.store)
        self.current = s
        return s


def report_html(data, y):
    first, last = data["window"]
    a, b = data["sampleRange"]
    rate = data["rateHz"]
    peak = max(0.0001, float(np.max(abs(y))))
    # Preserve short peaks in the print preview via a min/max envelope.
    step = max(1, len(y) // 850)
    coords = []
    for j in range(0, len(y), step):
        piece = y[j : j + step]
        for k in sorted({int(piece.argmin()), int(piece.argmax())}):
            coords.append(f"{(j+k)*900/len(y):.1f},{90-76*y[j+k]/peak:.1f}")
    rows = ""
    for i, ch, ct, mr in zip(data["contacts"], data["channels"], data["ctMm"], data["mriMm"]):
        rows += f"<tr><td>{i:02d}</td><td>{ch}</td><td>{', '.join(f'{x:.2f}' for x in ct)}</td><td>{', '.join(f'{x:.2f}' for x in mr)}</td></tr>"
    p = data["settings"]
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>联合复核 #{data['snapshot']}</title>
<style>body{{max-width:940px;margin:5% auto;padding:0 24px;color:#18354b;font:16px/1.7 'Microsoft YaHei',sans-serif}}
h1{{border-top:6px solid #167572;padding-top:16px}}b{{color:#116966}}table{{width:100%;border-collapse:collapse}}th,td{{text-align:left;padding:10px;border-bottom:1px solid #bccad5}}th{{background:#eef5f8}}small{{color:#51657a}}</style>
<b>IMAGE LEAD　｜　研究摘要　·　非临床用途</b><h1>电极与信号联合复核　#{data['snapshot']:03d}</h1>
<h3>{data['status']}　 /　冻结意见　{data['decision']}</h3>
<p>电极修订 #{data['shaftRevision']}　　配准 #{data['registration']}　　事件版本 {data['eventRevision']}　　采样率 {rate:g} Hz</p>
<h3>信号窗口　{first/rate:.3f} – {last/rate:.3f} s</h3>
<svg viewBox="0 0 900 180" width="100%"><rect width="900" height="180" fill="#f1f7fa"/>
<rect x="{(a-first)*900/(last-first)}" y="0" width="{(b-a)*900/(last-first)}" height="180" fill="#ffe1a2"/>
<polyline points="{' '.join(coords)}" fill="none" stroke="#146664" stroke-width="1.4"/></svg>
<p>黄色区间 [{a}, {b})　·　峰值绝对值 {peak:.2f} µV　·　{p['montage']}　·　高通 / 低通 / 陷波 {p['highpass']} / {p['lowpass']} / {p['notch']} Hz（0 关闭）</p>
<h3>触点位置　RAS+ mm</h3><table><tr><th>触点序号</th><th>通道序号</th><th>原 CT</th><th>主 MRI</th></tr>{rows}</table>
<p><small>双极导联按第一行减第二行计算。摘要反映导出时的版本状态。包含波形与坐标，请限制访问。完整证据与理由保留在本地项目。</small></p></html>"""
