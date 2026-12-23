"""G1. All writes run serially on the project worker."""

from dataclasses import replace
from datetime import datetime, timezone
from uuid import uuid4
from domain.events import check_event, parse_bundle, samples, select, template
from domain.intervals import window
from domain.validation import check_binding
from platform_core.models import Problem, Project, Session, SignalTicket
from platform_core.review import DECISIONS, REASONS, Event, Snapshot


def latest(snaps, rev):
    return next((s.number for s in reversed(snaps) if s.event.rev == rev), 0)


class ReviewCommands:
    selection = staticmethod(select)
    read_window = staticmethod(window)

    def restore(self, store, volume, cursor):
        recording, revisions, history = store.restore(self.signals)
        if recording and volume and recording.synthetic != volume.synthetic:
            raise Problem("项目中的合成与外部数据冲突。")
        heads = {}
        for e in revisions:
            if any(
                p.fit
                and (
                    not volume
                    or p.fit.volume != volume.digest
                    or volume.geometry.index(p.xyz) is None
                )
                for p in e.direct
            ):
                raise Problem("脑源结果与主参考 MRI 不一致。")
            heads[e.key] = check_event(recording, e)
        for i, s in enumerate(history, 1):
            if (
                s.number != i
                or s.recording != recording.digest
                or (s.volume and (not volume or s.volume != volume.digest))
                or s.decision not in DECISIONS
                or s.reason not in REASONS
                or s.omitted not in ("", "NO_LINK", "NOT_SELECTED", "UNMAPPED")
                or (
                    s.chosen
                    and (not s.volume or select(s.event, volume, s.chosen).state != "mapped")
                )
            ):
                raise Problem("复核证据与项目不一致。")
        return Session(store.project, volume, cursor, recording, tuple(heads.values()), history)

    def example(self, parent):
        project = Project("DEMO-" + uuid4().hex[:8], "SYNTH", "EXAM-A")
        staged = type(self)(self.factory, self.reader, self.signals)
        try:
            staged.create(parent, project)
            staged.confirm(staged.inspect(None), project.subject, project.exam)
            session = staged.confirm_signal(
                staged.inspect_signal(None), project.subject, project.exam
            )
            session = staged.confirm_series(
                staged.inspect_series(session, None, "CT"),
                project.subject,
                "CT-02",
                "CT-01",
                "植入后",
            )
        except Exception:
            staged.close()
            raise
        self._switch(staged.store)
        self.current = session
        return session

    def inspect_signal(self, path, depth=False):
        self.ticket = None
        if not self.store or self.current.recording:
            raise Problem("请先打开没有 EEG 的项目。")
        v = self.current.volume
        if (path is None and (not v or not v.synthetic)) or (path and v and v.synthetic):
            raise Problem("请先导入合成体模，合成数据与外部数据不能混用。")
        r = self.signals.depth() if depth and path is None else self.signals.read(path)
        if any(i.volume and i.volume.synthetic != r.synthetic for i in self.current.fusion.series):
            raise Problem("合成与外部数据不能混用。")
        self.ticket = SignalTicket(path, self.store.project, self.serial, r, depth and path is None)
        return self.ticket

    def confirm_signal(self, ticket, subject, exam, cursor=None):
        if (
            not self.store
            or not isinstance(ticket, SignalTicket)
            or self.ticket is not ticket
            or self.serial != ticket.serial
        ):
            raise Problem("信号预检已过期。")
        self.ticket = None
        check_binding(self.store.project, subject, exam)
        events = samples() if ticket.recording.synthetic else ()
        if ticket.depth_demo:
            events = tuple(
                Event(f"D{i:02d}", 1, k - 65, k + 110, "合成放电", channels)
                for i, (k, channels) in enumerate(
                    [
                        (5400, ("A03", "A04")),
                        (12550, ("A04", "A05")),
                        (20500, ("B04", "B05")),
                        (24250, ("B03", "B04")),
                    ],
                    1,
                )
            )
        r = self.store.commit_signal(ticket, events, self.signals)
        self.current = replace(
            self.current, recording=r, events=events, cursor=cursor or self.current.cursor
        )
        return self.current

    def require(self, session):
        if not self.store or session is not self.current or not session.recording:
            raise Problem("项目已切换或修订已更新，请重新选择。")

    def import_events(self, session, path):
        self.require(session)
        events = parse_bundle(self.store.bundle(path), session)
        existing = {e.key for e in session.events}
        if any(e.key in existing for e in events):
            raise Problem("事件代号已存在，请更换输入代号。")
        if any(any(not p.fit for p in e.direct) or e.groups for e in session.events) and any(
            e.direct or e.groups for e in events
        ):
            raise Problem("本版每个项目只接收一批外部定位。")
        self.store.append_events(events)
        self.current = replace(session, events=session.events + events)
        return self.current, events[0]

    def write_template(self, session, path):
        self.require(session)
        self.store.publish(path, template(session))

    def edit(self, session, prior, start, end, label, channels=()):
        self.require(session)
        if prior and prior not in session.events:
            raise Problem("事件已修订，请刷新。")
        if prior:
            e = Event(prior.key, prior.version + 1, start, end, label, prior.channels)
            events = tuple(e if x == prior else x for x in session.events)
        else:
            i = len(session.events) + 1
            used = {x.key for x in session.events}
            while f"E{i:02}" in used:
                i += 1
            e = Event(f"E{i:02}", 1, start, end, label, tuple(channels))
            events = session.events + (e,)
        self.store.append_events([check_event(session.recording, e)])
        self.current = replace(session, events=events)
        return self.current, e

    def review(self, session, event, chosen, decision, reason, note, previous, command):
        if not self.store or not session or self.current.recording is not session.recording:
            raise Problem("复核会话已过期。")
        if (
            decision not in DECISIONS
            or reason not in REASONS
            or not command
            or not note.strip()
            or len(note) > 500
        ):
            raise Problem("请填写复核决定、理由码和说明，最多 500 字。")
        for old in self.current.snapshots:
            if old.command == command:
                if (old.event, old.chosen, old.decision, old.reason, old.note, old.previous) != (
                    event,
                    chosen,
                    decision,
                    reason,
                    note,
                    previous,
                ):
                    raise Problem("同一命令内容发生冲突。")
                return self.current, old
        self.require(session)
        if event not in session.events or latest(session.snapshots, event.rev) != previous:
            raise Problem("事件或复核意见已更新。")
        v = session.volume
        result = select(event, v, chosen)
        if chosen and result.state != "mapped":
            raise Problem("定位尚未映射，无法采纳。")
        omitted = (
            ""
            if chosen
            else {"none": "NO_LINK", "blocked": "UNMAPPED"}.get(result.state, "NOT_SELECTED")
        )
        snap = Snapshot(
            len(session.snapshots) + 1,
            event,
            chosen,
            decision,
            reason,
            note,
            omitted,
            command,
            previous,
            session.recording.digest,
            v.digest if v else "",
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
            tuple(map(tuple, v.geometry.affine.tolist())) if v else (),
        )
        self.store.freeze(snap)
        self.current = replace(session, snapshots=session.snapshots + (snap,))
        return self.current, snap

    def export(self, session, snap, path):
        self.require(session)
        if snap not in session.snapshots or snap.decision == "PENDING":
            raise Problem("只能导出本项目的确认或驳回快照。")
        self.store.verify_assets(snap.recording, snap.volume)
        e = snap.event
        older = e not in session.events or latest(session.snapshots, e.rev) != snap.number
        point = select(e, session.volume, snap.chosen).point if snap.chosen else None
        i = next(i for i, x in enumerate(session.events, 1) if x.key == e.key)
        # No free text or third-party identifiers in a public summary.
        payload = dict(
            schemaVersion=1,
            projectCode=session.project.code,
            snapshotId=f"S{snap.number:04}",
            historical=older,
            eventRev=f"E{i:02}@{e.version}",
            segmentId="S1",
            sampleRange=[e.start, e.end],
            rateHz=session.recording.rate,
            decision=snap.decision,
            reasonCode=snap.reason,
            resultRev=f"P{i:02}-{e.direct.index(point)+1}@{e.version}" if point else None,
            origin=("local-ecd" if point.fit else "external") if point else None,
            sourceFrame="RAS-A" if point else None,
            unit="mm" if point else None,
            xyz=list(point.xyz) if point else None,
            chainRevs=[dict(rev="T@1", direction="inverse")] if point else [],
            omittedCode=snap.omitted or None,
        )
        self.store.publish(path, payload)
        return payload
