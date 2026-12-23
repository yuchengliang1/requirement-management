import math

from PySide6.QtCore import Qt, Signal, QSignalBlocker
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QFrame,
    QSlider,
    QSpinBox,
    QDoubleSpinBox,
    QCheckBox,
    QSizePolicy,
)

from .ui import button, label, row

MUTED = "color:#93a8bf; font-size:12px"
TAG = "color:#e1eaf6;font-size:13px;font-weight:600"


class Sidebar(QWidget):
    move = Signal(object)
    levels = Signal(float, float)
    reset = Signal()
    center = Signal()

    def __init__(self):
        super().__init__()
        self.setMinimumWidth(236)
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(14, 12, 14, 10)
        self.box.setSpacing(9)
        self.project = label("", "font-size:16px;font-weight:600;color:#ebf4fb")
        self.project.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.box.addWidget(self.project)
        self.exam = label("", MUTED)
        self.exam.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.box.addWidget(self.exam)
        self.acquisition = label("", "font:13px Consolas;color:#afc6dd;")
        self.box.addWidget(self.acquisition)
        self.divider()
        self.home = button("回到中心", style="link")
        self.home.clicked.connect(self.center)
        self.box.addLayout(row(label("体素定位", TAG), None, self.home))
        self.axes = []
        self.coords = []
        for i, axis in enumerate("IJK"):
            spin = QSpinBox()
            spin.setKeyboardTracking(False)
            spin.setFixedWidth(76)
            spin.valueChanged.connect(self.emit_index)
            self.axes.append(spin)
            axis_label = label(axis, "font:bold 14px Consolas;color:#c4d3e4")
            axis_label.setFixedWidth(12)
            world = label("", "color:#79ddcd;font:13px Consolas")
            self.coords.append(world)
            self.box.addLayout(row(axis_label, spin, None, world))
        self.box.addWidget(label("体素从 0 起算   ·   RAS / mm", MUTED))
        self.divider()
        restore = button("自动调窗", style="link")
        restore.clicked.connect(self.reset)
        self.box.addLayout(row(label("显示设置", TAG), None, restore))
        self.active = label("", MUTED)
        self.box.addWidget(self.active)
        self.fields = []
        self.sliders = []
        for title in ("窗宽  W", "窗位  L"):
            field = QDoubleSpinBox()
            field.setKeyboardTracking(False)
            field.setFixedWidth(102)
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(0, 1000)
            field.valueChanged.connect(lambda value, f=field, s=slider: self.field_change(f, s))
            slider.valueChanged.connect(
                lambda val, f=field: f.setValue(
                    f.minimum() + (f.maximum() - f.minimum()) * val / 1000
                )
            )
            self.fields.append(field)
            self.sliders.append(slider)
            self.box.addLayout(row(label(title, MUTED), None, field))
            self.box.addWidget(slider)
        self.sync = QCheckBox("同步三个切面的窗宽窗位")
        self.sync.setChecked(True)
        self.sync.clicked.connect(lambda on: self.emit_levels() if on else None)
        self.box.addWidget(self.sync)
        self.divider()
        self.evidence_title = label("事件证据", TAG)
        self.evidence = label("", MUTED)
        for item in (self.evidence_title, self.evidence):
            item.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            self.box.addWidget(item)
        self.evidence.setWordWrap(True)
        self.show_evidence(None, None)
        self.box.addStretch()
        self.divider()
        self.box.addWidget(label("操作提示", TAG))
        self.box.addWidget(
            label(
                "单击或拖动    移动十字线\n滚轮               切换层面\n双击               放大或还原",
                MUTED,
            )
        )

    def show_evidence(self, event, selection):
        self.evidence_title.setVisible(bool(event))
        self.evidence.setVisible(bool(event))
        self.evidence.clear()
        if not event:
            return
        self.evidence_title.setText(f"事件证据    {event.rev}")
        lines = [selection.message]
        p = selection.point
        if p:
            lines.append(f"{p.result}   ·   {p.method}")
            lines.append(f"{p.frame}    " + ", ".join(f"{x:g}" for x in p.xyz) + " mm")
            if p.fit:
                f = p.fit
                lines.append(p.source)
                lines.append(f"距此 ≥ 20 mm 的最佳拟合 {f.distant:.2%}")
                if f.score - f.distant < 0.01:
                    lines.append("多处拟合接近，空间区分度低")
                if f.edge:
                    lines.append("接近球模型搜索边界")
            else:
                lines.append(f"来源    {p.source}")
        if event.groups:
            group = event.groups[0]
            lines.extend(
                [
                    "",
                    f"组级    {group.group}   ·   {group.result}",
                    f"共 {len(event.groups)} 条组级结果，仅供参考",
                ]
            )
        self.evidence.setText("\n".join(lines))

    def divider(self):
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet("background:#293647; margin:0")
        self.box.addSpacing(3)
        self.box.addWidget(line)
        self.box.addSpacing(3)

    def emit_index(self):
        self.move.emit(tuple(s.value() for s in self.axes))

    def emit_levels(self):
        self.levels.emit(*(f.value() for f in self.fields))

    def field_change(self, field, slider, notify=True):
        with QSignalBlocker(slider):
            slider.setValue(
                round(
                    1000 * (field.value() - field.minimum()) / (field.maximum() - field.minimum())
                )
            )
        if notify:
            self.emit_levels()

    def bind(self, session):
        project, volume = session.project, session.volume
        title = project.code if project else "示例工作区"
        exam = f"{project.subject}   /   {project.exam}" if project else "DEMO   /   内置合成体模"
        self.project.setText(title)
        self.project.setToolTip(title)
        self.exam.setText(exam)
        self.exam.setToolTip(exam)
        self.acquisition.setText(
            " × ".join(map(str, volume.geometry.shape)) + "  vox" if volume else "等待导入"
        )
        self.setEnabled(volume is not None)
        if not volume:
            for axis, coord in zip(self.axes, self.coords):
                with QSignalBlocker(axis):
                    axis.setRange(0, 0)
                coord.setText("—")
            self.active.setText("暂无影像")
            return
        for box, n in zip(self.axes, volume.geometry.shape):
            with QSignalBlocker(box):
                box.setRange(0, n - 1)
        lo, hi = volume.limits
        diff = hi - lo
        for field, bounds in zip(self.fields, [(diff / 1000, diff * 3), (lo - diff, hi + diff)]):
            with QSignalBlocker(field):
                field.setDecimals(max(1, 4 - math.floor(math.log10(diff))))
                field.setRange(*bounds)
                field.setSingleStep(diff / 100)

    def position(self, index, ras):
        for i, box in enumerate(self.axes):
            with QSignalBlocker(box):
                box.setValue(index[i])
            self.coords[i].setText(f"{'RAS'[i]} {ras[i]:+7.2f}")

    def show_levels(self, panel):
        self.active.setText(panel.plane.title + "   /   " + panel.plane.english)
        for f, s, value in zip(self.fields, self.sliders, panel.canvas.settings):
            with QSignalBlocker(f):
                f.setValue(value)
            self.field_change(f, s, False)
