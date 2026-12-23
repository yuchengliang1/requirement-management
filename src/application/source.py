"""G. Stage a fit, then append a candidate only after explicit user action."""

from dataclasses import replace
from uuid import uuid4
from computing.dipole import fit_dipole
from domain.intervals import window
from domain.events import check_event, select
from domain.source import demonstration, forward, template
from platform_core.models import Problem
from platform_core.review import Point


class SourceCommands:
    def source_template(self, session, path):
        self.require(session)
        self.store.publish(path, template(session))

    def estimate(self, session, event, path=None, reuse=""):
        self.source_ticket = None
        r, v = session.recording, session.volume
        if not r or not v or event not in session.events:
            raise Problem("请先选中已有事件并加载主参考 MRI 与头皮 EEG。")
        if session.project:
            self.require(session)
        elif self.store or not r.synthetic:
            raise Problem("请先保存项目。")
        base = max(1, round(r.rate * 0.1))
        if event.start < base:
            raise Problem("事件前需保留约 100 ms 连续基线，请重新划选事件。")
        if event.end - event.start < 3 or event.end - event.start > 10 * r.rate:
            raise Problem("请选择至少 3 个采样点、最长 10 秒的单一事件。")
        if r.synthetic:
            if path or reuse:
                raise Problem("示例仅使用内置合成球模型。")
            doc = demonstration(session)
        elif path:
            doc = self.store.read_forward(path)
        elif reuse:
            doc = self.store.saved_forward(reuse)
        else:
            raise Problem("缺少电极坐标和头模型，请先生成并补齐模型模板。")
        model = forward(session, doc)
        if any(p.channel in model.names for a in session.lab.shafts for p in a.contacts):
            raise Problem("模型使用了标为颅内触点的通道，禁止用于本版头皮脑源估计。")
        if reuse and model.fingerprint != reuse:
            raise Problem("原正向模型内容已变动。")
        if session.project:
            self.store.verify_assets(r.digest, v.digest)
        indexes = tuple(r.channels.index(c) for c in model.names)
        if len(indexes) * (event.end - event.start + base) > 2000000:
            raise Problem("脑电区间过大，请缩短事件或减少通道。")
        data = window(r, event.start - base, event.end, indexes)
        xyz, fit = fit_dipole(model, data, event.start, r.rate, r.digest, v.digest)
        model_name = (
            "合成球模型"
            if r.synthetic
            else ("均匀球模型" if fit.model == "sphere" else "外部导联场")
        )
        summary = (
            f"{model_name} · {len(indexes)} 导 · {fit.peak/r.rate:.4f} s · 拟合 {fit.score:.2%}"
        )
        number = 1 + sum(p.fit is not None for p in event.direct)
        point = Point(
            f"脑源 {number}", "local:" + uuid4().hex, "RAS-A", xyz, summary, "单偶极子", fit=fit
        )
        if v.geometry.index(xyz) is None:
            raise Problem("结果超出 MRI。")
        if session.project:
            self.source_ticket = (session, event, point, doc)
        return point

    def discard_source(self, point):
        if self.source_ticket and self.source_ticket[2] is point:
            self.source_ticket = None

    def attach_source(self, session, event, point):
        self.require(session)
        ticket = self.source_ticket
        self.source_ticket = None
        if (
            not ticket
            or ticket[0] is not session
            or ticket[1] is not event
            or ticket[2] is not point
            or event not in session.events
        ):
            raise Problem("候选已过期，请回到当前事件重新计算。")
        self.store.verify_assets(session.recording.digest, session.volume.digest)
        for p in event.direct:
            if p.fit == point.fit and p.xyz == point.xyz:
                return session, event, p.link
        revision = replace(event, version=event.version + 1, direct=event.direct + (point,))
        check_event(session.recording, revision)
        if select(revision, session.volume, point.link).state != "mapped":
            raise Problem("候选尚未映射到影像。")
        self.store.append_source(revision, point.fit.fingerprint, ticket[3])
        self.current = replace(
            session, events=tuple(revision if e == event else e for e in session.events)
        )
        return self.current, revision, point.link
