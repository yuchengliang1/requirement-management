"""G1. Append-only, per-pair registration decisions. Candidate work is isolated from writes."""

from dataclasses import replace, asdict
from datetime import datetime, timezone
from pathlib import Path
import numpy as np

from computing.rigid import solve, synthetic_scan, bright_components
from domain.registration import (
    matrix,
    packed,
    map_point,
    adjust,
    center,
    check_overlap,
    validate_record,
    landmark_pose,
    distances,
)
from domain.validation import check_header, check_project
from platform_core.fusion import Series, Marker, Entry, Acquisition
from platform_core.models import Volume, Problem, Header, Project


def primary(project, v):
    return Series("MR0", project.exam if project else "MR-01", "MRI", "T1", "未知", "", v.digest, v)


def sample_layer(v):
    # Same anatomical phantom, alternative contrast and pose. Truth is used only by tests.
    t = adjust(np.eye(4), np.zeros(3), [9, -6, 4, 1, -2, 4])
    a = (np.linalg.inv(t) @ v.geometry.affine).astype(np.float32).astype(float)
    geo = check_header(Header(v.geometry.shape, "float32", "mm", a, a))
    pixels = synthetic_scan(v)
    pixels.flags.writeable = False
    return Volume(geo, pixels, (-980.0, 2050.0), "synthetic-ct", True)


class FusionCommands:
    move_matrix = staticmethod(adjust)
    origin = staticmethod(center)
    project_xyz = staticmethod(map_point)
    fit_points = staticmethod(landmark_pose)
    candidates = staticmethod(bright_components)
    residuals = staticmethod(distances)

    @staticmethod
    def register(fixed, moving, initial, stop, progress):
        initial = matrix(initial)
        check_overlap(fixed.geometry, moving.geometry, initial)
        result = solve(fixed, moving, initial, stop, progress)
        check_overlap(fixed.geometry, moving.geometry, result)
        return matrix(result)

    def fusion_session(self, s):
        if self.store is None or self.current is not s:
            raise Problem("项目或输入修订已改变，请重新选择。")

    def scan_series(self, folder):
        return self.reader.scan(folder)

    def inspect_series(self, session, source, modality):
        self.fusion_session(session)
        self.ticket = None
        unit = date = ""
        if source is None:
            if not session.volume or not session.volume.synthetic:
                raise Problem("合成 CT 需搭配内置合成 MRI。")
            v = sample_layer(session.volume)
            modality = "CT"
        elif isinstance(source, Path):
            v = self.reader.read(source, check_header)
        else:
            if source.subject and source.subject != session.project.subject:
                raise Problem("DICOM 受试者代号不匹配，请使用与项目一致的脱敏标识。")
            v, unit = self.reader.read_series(source, check_header)
            date = source.acquired
            modality = source.modality
        if modality not in ("CT", "MRI", "CTA", "PET", "SPECT"):
            raise Problem("未知模态。")
        self.check_assets(session, v)
        self.ticket = Acquisition(
            v, session, source if isinstance(source, Path) else None, modality, unit, date, source
        )
        return self.ticket

    def check_assets(self, session, v):
        if session.recording and session.recording.synthetic != v.synthetic:
            raise Problem("不能混合外部数据和合成数据。")
        for layer in session.fusion.series:
            if layer.digest == v.digest:
                raise Problem("该影像已经导入。")
            if layer.volume and layer.volume.synthetic != v.synthetic:
                raise Problem("不能混合外部数据和合成数据。")
        if (
            sum(layer.volume.pixels.nbytes for layer in session.fusion.series if layer.volume)
            + v.pixels.nbytes
            > 1024**3
        ):
            raise Problem("项目解码后影像合计超过预览上限 1 GiB。")

    def confirm_series(self, ticket, subject, exam, name, stage):
        if not isinstance(ticket, Acquisition) or ticket is not self.ticket:
            raise Problem("预检已失效。")
        self.ticket = None
        s = ticket.session
        self.fusion_session(s)
        if subject != s.project.subject:
            raise Problem("受试者代号不匹配，导入已阻止。")
        check_project(Project(s.project.code, subject, exam))
        if (
            not name.strip()
            or not name.isprintable()
            or len(name) > 40
            or stage not in ("未知", "植入前", "植入后", "随访")
        ):
            raise Problem("请核对序列代号和采集阶段。")
        if ticket.source is not None and not ticket.path:
            if (
                self.reader.read_series(ticket.source, check_header)[0].digest
                != ticket.volume.digest
            ):
                raise Problem("DICOM 内容已经变化，请重新预检。")
        f = s.fusion
        if any((x.name, x.exam) == (name, exam) for x in f.series):
            raise Problem("该检查已有同名序列。")
        main = ticket.modality == "MRI" and not s.volume
        key = "MR0" if main else f"IMG{len(f.series)+1:03}"
        series = Series(
            key,
            exam,
            ticket.modality,
            name,
            stage,
            ticket.unit,
            ticket.volume.digest,
            ticket.volume,
            ticket.acquired,
        )
        series = self.store.store_series(series, ticket.path)
        self.current = replace(
            s,
            fusion=replace(f, series=f.series + (series,)),
            volume=series.volume if main else s.volume,
            cursor=series.volume.geometry.center if main else s.cursor,
        )
        return self.current

    def restore_series(self, store, session):
        f = store.restore_fusion(session.volume, self.reader, check_header)
        modes = {i.volume.synthetic for i in f.series if i.volume}
        if session.recording:
            modes.add(session.recording.synthetic)
        if len(modes) > 1:
            raise Problem("合成与外部数据冲突。")
        heads = {}
        for i, e in enumerate(f.history, 1):
            validate_record(f, e)
            k = (e.fixed, e.moving)
            old = heads.get(k)
            if e.number != i or e.previous != (old.number if old else 0):
                raise Problem("配准版本链不完整。")
            if e.action == "ACCEPT":
                heads[k] = e
            elif e.action in ("FREEZE", "REVOKE"):
                if not old or e.matrix != old.matrix:
                    raise Problem("快照或撤销未绑定生效版本。")
                if e.action == "REVOKE":
                    del heads[k]
        for p in f.markers:
            layer = f.get(p.series)
            if not layer or (layer.volume and layer.volume.geometry.index(p.xyz) is None):
                raise Problem("原图标记无效。")
        return replace(session, fusion=f)

    def mark(self, s, key, xyz, name, channel=""):
        self.fusion_session(s)
        layer = s.fusion.get(key)
        if not layer or not layer.volume or layer.volume.geometry.index(xyz) is None:
            raise Problem("标记超出原图覆盖。")
        if (
            not name.strip()
            or len(name) > 32
            or not name.isprintable()
            or any(p.name == name and p.series == key for p in s.fusion.markers)
        ):
            raise Problem("请使用唯一研究标记代号。")
        if channel and (not s.recording or channel not in s.recording.channels):
            raise Problem("请明确选择本项目的通道。")
        point = Marker(key, name, tuple(map(float, xyz)), channel)
        self.store.verify_series(layer)
        self.store.append_marker(point)
        self.current = replace(s, fusion=replace(s.fusion, markers=s.fusion.markers + (point,)))
        return self.current

    def record(
        self,
        s,
        fixed,
        moving,
        action,
        t,
        method,
        view,
        author,
        note,
        checks=(),
        initial=None,
        landmarks=(),
    ):
        self.fusion_session(s)
        f = s.fusion
        a, b = f.get(fixed), f.get(moving)
        if not a or not b or not a.volume or not b.volume:
            raise Problem("请恢复两份影像原件。")
        old = f.active(fixed, moving)
        if not author.strip() or len(author) > 40 or len(note) > 500:
            raise Problem("需填写操作者代号，说明限 500 字。")
        if action in ("FREEZE", "REVOKE"):
            if not old:
                raise Problem("没有生效版。")
            t, initial, method, checks = old.matrix, old.initial, old.method, old.checks
            landmarks = old.landmarks
        if action != "DRAFT" and not note.strip():
            raise Problem("请填写用途、局限或操作理由。")
        markers = tuple(p for p in f.markers if p.series in (fixed, moving))
        entry = Entry(
            len(f.history) + 1,
            fixed,
            moving,
            a.digest,
            b.digest,
            action,
            packed(t),
            method,
            author,
            note,
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
            view,
            old.number if old else 0,
            markers,
            tuple(checks),
            packed(t if initial is None else initial),
            tuple(landmarks),
        )
        validate_record(f, entry)
        if action != "REVOKE":
            self.store.verify_series(a)
            self.store.verify_series(b)
        self.store.append_entry(entry)
        self.current = replace(s, fusion=replace(f, history=f.history + (entry,)))
        return self.current

    def export_fusion(self, s, e, path):
        self.fusion_session(s)
        f = s.fusion
        if e not in f.history or e.action != "FREEZE":
            raise Problem("仅允许导出已冻结快照。")
        for k in (e.fixed, e.moving):
            self.store.verify_series(f.get(k))
        if any(x.action == "REVOKE" and x.previous == e.previous for x in f.history):
            raise Problem("该版已撤销，禁止导出空间结果。")
        current = f.active(e.fixed, e.moving)
        data = dict(
            schemaVersion=1,
            study=s.project.code,
            snapshot=e.number,
            registration=e.previous,
            historical=not current or current.number != e.previous,
            fixed=e.fixed,
            moving=e.moving,
            coordinates="moving RAS mm -> fixed RAS mm",
            matrix=e.matrix,
            display=asdict(e.view),
            marks=[dict(id=i, series=p.series, xyz=p.xyz) for i, p in enumerate(e.markers, 1)],
        )
        self.store.publish(path, data)
        return data
