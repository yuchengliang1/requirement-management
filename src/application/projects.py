"""G1. Serialized commands, including all access to the owned project handle."""

from dataclasses import replace

from domain.validation import check_binding, check_header, check_project
from platform_core.models import Problem, Project, Reader, Session, Store, Ticket
from domain.events import samples
from .review import ReviewCommands
from .source import SourceCommands
from .lab import LabCommands
from .analysis import AnalysisCommands
from .regions import RegionCommands
from .structures import StructureCommands
from .fusion import FusionCommands, primary, sample_layer
from platform_core.fusion import Series, Fusion


class Projects(
    ReviewCommands,
    FusionCommands,
    SourceCommands,
    LabCommands,
    AnalysisCommands,
    RegionCommands,
    StructureCommands,
):
    def __init__(self, store_factory, reader: Reader, signals):
        self.factory = store_factory
        self.signals = signals
        self.current = None
        self.reader = reader
        self.store: Store | None = None
        self.serial = 0
        self.source_ticket = None
        self.ticket = None

    def demo(self):
        volume = self.reader.read(None, check_header)
        ct = sample_layer(volume)
        f = Fusion(
            (
                primary(None, volume),
                Series("IMG002", "CT-02", "CT", "CT-01", "植入后", "", ct.digest, ct),
            )
        )
        return Session(
            None, volume, volume.geometry.center, self.signals.read(None), samples(), fusion=f
        )

    def create(self, parent, project: Project, cursor=None):
        check_project(project)
        self.save(cursor)
        store = self.factory.create(parent, project)
        self._switch(store)
        self.current = Session(project, None, None)
        return self.current

    def open(self, path, cursor=None):
        self.save(cursor)
        new = self.factory.open(path)
        try:
            check_project(new.project)
            volume = None
            position = None
            if new.source is not None:
                volume = self.reader.read(new.source, check_header)
                if volume.digest != new.digest:
                    raise Problem("影像内容与导入时不一致，请恢复原项目备份。")
                volume = replace(volume, synthetic=new.synthetic)
                position = new.cursor or volume.geometry.center
                if len(position) != 3 or any(
                    type(i) is not int or not 0 <= i < n
                    for i, n in zip(position, volume.geometry.shape)
                ):
                    raise Problem("项目中的十字线位置无效。")
            session = self.restore_series(new, self.restore(new, volume, position))
            session = self.restore_lab(new, session)
            session = self.restore_regions(new, session)
        except Exception:
            new.close()
            raise
        self._switch(new)
        self.current = session
        return self.current

    def _switch(self, store):
        if self.store:
            self.store.close()
        self.store = store
        self.current = None
        self.serial += 1
        self.source_ticket = None
        self.ticket = None

    def inspect(self, path):
        self.ticket = None
        if not self.store or self.store.source:
            raise Problem("请新建或打开空项目。当前版本每个项目保存一份影像。")
        volume = self.reader.read(path, check_header)
        self.check_assets(self.current, volume)
        if self.current.recording and self.current.recording.synthetic != volume.synthetic:
            raise Problem("不能将合成数据与外部数据混用。")
        self.ticket = Ticket(path, self.store.project, self.serial, volume)
        return self.ticket

    def cancel(self):
        self.ticket = None

    def confirm(self, ticket, subject, exam):
        if (
            self.store is None
            or not isinstance(ticket, Ticket)
            or ticket is not self.ticket
            or ticket.serial != self.serial
        ):
            raise Problem("预检已过期，请重新选择影像。")
        self.ticket = None
        check_binding(self.store.project, subject, exam)
        self.store.commit(ticket)
        v = replace(ticket.volume, digest=self.store.digest)
        f = self.current.fusion
        self.current = replace(
            self.current,
            volume=v,
            fusion=replace(f, series=f.series + (primary(ticket.project, v),)),
            cursor=ticket.volume.geometry.center,
        )
        return self.current

    def save(self, cursor):
        if self.store and self.store.source and cursor is not None:
            self.store.save(cursor)

    def close(self, cursor=None):
        self.save(cursor)
        self._switch(None)
