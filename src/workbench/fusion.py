"""A. Separate candidate, published and historical views. Workers only return poses."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from functools import partial
from pathlib import Path
from threading import Event
import numpy as np
from PySide6.QtCore import Qt, Signal, QSignalBlocker
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QComboBox,
    QDoubleSpinBox,
    QSlider,
    QGridLayout,
    QSizePolicy,
    QFileDialog,
    QScrollArea,
    QProgressBar,
    QInputDialog,
)
from platform_core.fusion import Display
from platform_core.models import Problem
from visualization.overlay import Overlay
from .image_dialogs import DECISION, decision, point_dialog, add_image
from .fusion_views import Inspection
from .ui import label, button, row
from .sidebar import TAG, MUTED

ACCENT = "color:#65deca;font-weight:600"
GOLD = "color:#ffca7b;font-weight:600"


def combo(options=()):
    c = QComboBox()
    c.addItems(options)
    c.setMinimumContentsLength(4)
    c.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    return c


def spin(low, high, step):
    f = QDoubleSpinBox()
    f.setDecimals(2)
    f.setRange(low, high)
    f.setSingleStep(step)
    f.setKeyboardTracking(False)
    f.setMinimumWidth(56)
    f.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
    return f


def levels(s):
    lo, hi = s.volume.limits
    return (hi - lo, (hi + lo) / 2)


def description(s):
    return f"{s.modality}   /   {s.exam}   ·   {s.name}" + ("   缺失" if not s.volume else "")


def assign(box, v):
    with QSignalBlocker(box):
        box.setValue(float(v) if isinstance(box, QDoubleSpinBox) else int(v))


class FusionPage(QWidget):
    finished = Signal(int, object)
    progress = Signal(int, int)

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.g = win.projects
        self.executor = ThreadPoolExecutor(max_workers=1)
        self.finished.connect(self.solved, Qt.ConnectionType.QueuedConnection)
        self.progress.connect(self.update_progress, Qt.ConnectionType.QueuedConnection)
        self.serial = 0
        self.stop = None
        self.a = self.b = self.active = self.loaded = None
        self.session = None
        self.working = False
        self.history_mode = False
        self.silent = False
        self.index = None
        self.native_index = None
        self.deltas = []
        self.pairs = []
        self.first = None
        self.forward = []
        self.setStyleSheet("QPushButton{padding:6px 10px}")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(9, 7, 9, 7)
        layout.setSpacing(8)
        self.ref, self.mov = combo(), combo()
        self.ref.currentIndexChanged.connect(self.reset_moving)
        self.mov.currentIndexChanged.connect(self.pair)
        self.add = button("添加影像", "import")
        self.add.clicked.connect(lambda: add_image(win))
        line = row(
            label("移动影像", MUTED), self.mov, label("  →  参考影像", MUTED), self.ref, self.add
        )
        line.setStretch(1, 1)
        line.setStretch(3, 1)
        layout.addLayout(line)
        self.state = label("", GOLD)
        self.status = label("", MUTED)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.kind = combo(("三切面", "对照", "原图"))
        self.kind.setToolTip("原图可独立浏览移动影像并保存标记。对照模式比较同一物理平面。")
        self.plane = combo(("轴位", "冠状位", "矢状位"))
        self.kind.currentIndexChanged.connect(self.refresh)
        self.plane.currentIndexChanged.connect(self.refresh)
        line = row(self.state, self.status, self.kind, self.plane)
        line.setStretch(1, 1)
        layout.addLayout(line)
        self.viewer = Inspection()
        self.viewer.changed.connect(self.navigate)
        layout.addWidget(self.viewer, 1)
        self.empty = label("请先添加影像序列。", MUTED)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.empty, 1)
        self.coords = label("", "font:13px Consolas;color:#9ee0d9")
        self.coords.setWordWrap(True)
        layout.addWidget(self.coords)
        self.point_role = combo(("独立核对", "参与求解"))
        self.capture = button("开始配对")
        self.capture.clicked.connect(self.capture_pair)
        self.fit = button("标志点配准")
        self.fit.clicked.connect(self.fit_pairs)
        self.discard = button("移除末对")
        self.discard.clicked.connect(self.undo_pair)
        self.errors = label("", MUTED)
        self.errors.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        line = row(self.point_role, self.capture, self.discard, self.fit, self.errors)
        line.setStretch(4, 1)
        layout.addLayout(line)
        self.orig = button("初始位置")
        self.orig.clicked.connect(self.reset_pose)
        self.active_button = button("查看生效版")
        self.active_button.clicked.connect(self.show_active)
        self.use = button("联合复核 →", style="primary")
        self.use.clicked.connect(lambda: self.apply_active(True))
        self.entries = combo()
        self.entries.activated.connect(self.load_history)
        self.export = button("导出快照")
        self.export.clicked.connect(self.export_snapshot)
        line = row(self.orig, self.active_button, self.entries, self.export, self.use)
        line.setStretch(2, 1)
        layout.addLayout(line)
        self.record_text = label("", MUTED)
        self.record_text.setWordWrap(True)
        layout.addWidget(self.record_text)
        self.markers = combo()
        self.markers.activated.connect(self.go_point)
        self.mark = button("原图标记")
        self.correct = button("修订标记")
        self.correct.clicked.connect(self.revise_mark)
        self.find = button("高亮候选")
        self.find.clicked.connect(self.search_ct)
        self.mark.clicked.connect(self.add_mark)
        self.freeze = button("冻结快照")
        self.freeze.clicked.connect(partial(self.write, "FREEZE"))
        self.revoke = button("撤销生效")
        self.revoke.clicked.connect(partial(self.write, "REVOKE"))
        line = row(
            label("研究标记", TAG),
            self.markers,
            self.find,
            self.mark,
            self.correct,
            self.freeze,
            self.revoke,
        )
        line.setStretch(1, 1)
        layout.addLayout(line)
        self.build_controls()

    def build_controls(self):
        self.controls = QWidget()
        self.controls.setMinimumWidth(230)
        self.controls.setStyleSheet("QPushButton{padding:6px 7px} QDoubleSpinBox{padding:4px}")
        l = QVBoxLayout(self.controls)
        l.setContentsMargins(12, 12, 12, 12)
        l.setSpacing(8)
        self.mode = combo(("融合", "棋盘格", "参考", "移动"))
        self.palette = combo(("琥珀", "灰阶", "青绿"))
        l.addLayout(row(label("图层显示", TAG), self.mode, self.palette))
        self.alpha = QSlider(Qt.Orientation.Horizontal)
        self.alpha.setRange(0, 100)
        self.alpha.setValue(65)
        self.percent = label("65%", ACCENT)
        l.addLayout(row(label("不透明度", MUTED), self.alpha, self.percent))
        self.auto_window = button("还原窗值", style="link")
        self.auto_window.clicked.connect(lambda: self.reset_levels())
        l.addLayout(row(label("独立调窗", TAG), None, self.auto_window))
        grid = QGridLayout()
        self.fields = []
        for i, name in enumerate(("窗宽", "窗位")):
            grid.addWidget(label(name, MUTED), 0, i + 1)
        for i, title in enumerate(("参考", "移动")):
            grid.addWidget(label(title, MUTED), i + 1, 0)
            for j in range(2):
                f = spin(0.01 if not j else -1e12, 1e12, 5)
                self.fields.append(f)
                grid.addWidget(f, i + 1, j + 1)
                f.valueChanged.connect(self.refresh)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(2, 1)
        l.addLayout(grid)
        for c in (self.mode, self.palette):
            c.currentIndexChanged.connect(self.refresh)
        self.alpha.valueChanged.connect(self.refresh)
        l.addSpacing(8)
        l.addWidget(label("刚性配准", TAG))
        self.auto = button("自动配准", style="primary")
        self.auto.clicked.connect(self.start)
        self.cancel = button("取消")
        self.cancel.clicked.connect(self.cancel_job)
        self.cancel.setEnabled(False)
        l.addLayout(row(self.auto, self.cancel))
        self.bar = QProgressBar()
        self.bar.hide()
        self.bar.setMaximumHeight(16)
        l.addWidget(self.bar)
        self.pivot = label("", MUTED)
        self.pivot.setWordWrap(True)
        l.addWidget(self.pivot)
        grid = QGridLayout()
        self.values = []
        for i, name in enumerate(("R", "A", "S")):
            grid.addWidget(label(name, ACCENT), 0, i + 1)
            grid.setColumnStretch(i + 1, 1)
        for i, u in enumerate(("mm", "°")):
            grid.addWidget(label(u, MUTED), i + 1, 0)
            for j in range(3):
                limit = 360 if i else 1000
                f = spin(-limit, limit, 0.5)
                self.values.append(f)
                grid.addWidget(f, i + 1, j + 1)
                f.valueChanged.connect(self.adjust)
        l.addLayout(grid)
        self.undo = button("撤销")
        self.redo = button("重做")
        self.zero = button("归零")
        self.undo.clicked.connect(lambda: self.replay(self.deltas, self.forward))
        self.redo.clicked.connect(lambda: self.replay(self.forward, self.deltas))
        self.zero.clicked.connect(lambda: self.set_delta((0.0,) * 6))
        l.addLayout(row(self.undo, self.redo, self.zero))
        l.addSpacing(6)
        l.addWidget(label("候选复核", TAG))
        self.draft = button("存草稿")
        self.reject = button("退回")
        self.accept = button("核对并采用", style="primary")
        for b, act in [(self.accept, "ACCEPT"), (self.draft, "DRAFT"), (self.reject, "REJECT")]:
            b.clicked.connect(partial(self.write, act))
        l.addLayout(row(self.draft, self.reject))
        l.addWidget(self.accept)
        self.tip = label("", MUTED)
        self.tip.setWordWrap(True)
        l.addWidget(self.tip)
        l.addStretch()
        self.info = label("", MUTED)
        self.info.setWordWrap(True)
        l.addWidget(self.info)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(self.controls)

    def bind(self, s):
        self.cancel_job()
        self.session = s
        self.add.setEnabled(bool(s.project))
        self.a = self.b = None
        with QSignalBlocker(self.ref):
            self.ref.clear()
            for x in s.fusion.series:
                if x.modality == "MRI":
                    self.ref.addItem(description(x), x.key)
            if self.ref.findData("MR0") >= 0:
                self.ref.setCurrentIndex(self.ref.findData("MR0"))
        self.reset_moving()

    def reset_moving(self):
        f = self.win.session.fusion
        with QSignalBlocker(self.mov):
            self.mov.clear()
            for x in f.series:
                if x.key != self.ref.currentData():
                    self.mov.addItem(description(x), x.key)
            self.mov.setCurrentIndex(self.mov.count() - 1)
        self.pair()

    def pair(self):
        self.cancel_job()
        f = self.win.session.fusion
        self.a, self.b = f.get(self.ref.currentData()), f.get(self.mov.currentData())
        a, b = self.a, self.b
        self.active = f.active(a.key, b.key) if a and b else None
        self.loaded = None
        self.viewer.setup(a.volume if a else None, b.volume if b else None)
        self.index = a.volume.geometry.center if a and a.volume else None
        self.native_index = b.volume.geometry.center if b and b.volume else None
        self.info.setText("")
        if b and b.volume:
            g = b.volume.geometry
            self.info.setText(
                f"{b.stage}    {b.acquired}    {b.unit or '原始灰度'}\n{' × '.join(map(str,g.shape))}   ·   {' / '.join(f'{x:.2f}' for x in g.spacing)} mm"
            )
        self.pivot.setText(
            "增量调整   ·   绕参考中心旋转"
            if not self.index
            else "绕参考中心旋转   ·   RAS mm\n"
            + ",  ".join(f"{x:.1f}" for x in self.g.origin(a.volume.geometry))
        )
        self.fill_history()
        self.reset_levels(False)
        with QSignalBlocker(self.kind):
            self.kind.setCurrentIndex(0 if self.index else 2)
        self.set_pose(self.active)

    def fill_history(self):
        f = self.win.session.fusion
        self.entries.clear()
        self.entries.addItem("版本与快照…", None)
        if self.a and self.b:
            for e in reversed(f.history):
                if (e.fixed, e.moving) == (self.a.key, self.b.key):
                    self.entries.addItem(
                        f"#{e.number:02}  {DECISION[e.action]}   ·   {e.stamp[:16].replace('T',' ')}",
                        e,
                    )
        self.fill_markers()

    def fill_markers(self):
        self.markers.clear()
        self.markers.addItem("选择标记以定位…", None)
        for p in self.points():
            self.markers.addItem(
                f"{p.name}   ·   {p.series}" + (f"   /   {p.channel}" if p.channel else ""), p
            )

    def points(self):
        return (
            self.loaded.markers
            if self.loaded and self.loaded.action == "FREEZE"
            else tuple(
                p for p in self.win.session.fusion.markers if self.b and p.series == self.b.key
            )
        )

    def reset_levels(self, redraw=True):
        for i, x in enumerate((self.a, self.b)):
            if x and x.volume:
                for field, value in zip(self.fields[2 * i :], levels(x)):
                    assign(field, value)
        if redraw is not False:
            self.refresh()

    def set_pose(self, entry):
        self.first = None
        self.pairs = list(entry.landmarks) if entry else []
        self.loaded = entry
        self.base = np.array(entry.matrix) if entry else np.eye(4)
        self.t = self.base.copy()
        self.delta = (0.0,) * 6
        self.deltas.clear()
        self.forward.clear()
        self.method = entry.method if entry else "手动"
        self.initial = np.array(entry.initial) if entry else self.base.copy()
        for f in self.values:
            assign(f, 0)
        self.fill_markers()
        self.refresh()

    def undo_pair(self):
        if self.first:
            self.first = None
        elif self.pairs:
            self.pairs.pop()
        self.refresh()

    def capture_pair(self):
        if self.first is None:
            self.first = ("fit" if self.point_role.currentIndex() else "check", None)
            self.kind.setCurrentIndex(2)
        elif self.first[1] is None:
            self.first = (
                self.first[0],
                tuple(map(float, self.b.volume.geometry.world(self.native_index))),
            )
            self.mode.setCurrentText("参考")
            self.kind.setCurrentIndex(0)
        else:
            role, p = self.first
            q = tuple(map(float, self.a.volume.geometry.world(self.index)))
            if any(np.allclose(p, u) or np.allclose(q, v) for _, u, v in self.pairs):
                self.win.report(Problem("该点已经参与配对。请选取其他标志点。"))
                return
            self.pairs.append((role, p, q))
            self.first = None
            self.mode.setCurrentText("融合")
        self.refresh()

    def fit_pairs(self):
        try:
            pose = self.g.fit_points(self.pairs)
        except Problem as exc:
            self.win.report(exc)
            return
        pairs = self.pairs
        initial = self.t.copy()
        self.reset_pose()
        self.pairs = pairs
        self.initial = initial
        self.base = self.t = pose
        self.method = "标志点刚性配准"
        self.mode.setCurrentText("融合")
        self.refresh()

    def reset_pose(self):
        self.entries.setCurrentIndex(0)
        self.set_pose(None)

    def show_active(self):
        self.entries.setCurrentIndex(0)
        self.set_pose(self.active)

    def load_history(self, i):
        e = self.entries.itemData(i)
        if not e:
            self.show_active()
            return
        self.index = e.view.index
        for ctrl, text in [(self.mode, e.view.mode), (self.palette, e.view.palette)]:
            with QSignalBlocker(ctrl):
                ctrl.setCurrentText(text)
        assign(self.alpha, e.view.alpha)
        for field, value in zip(self.fields, e.view.fixed_levels + e.view.moving_levels):
            assign(field, value)
        with QSignalBlocker(self.plane):
            self.plane.setCurrentIndex(e.view.plane)
        with QSignalBlocker(self.kind):
            self.kind.setCurrentIndex(0)
        self.set_pose(e)

    def replay(self, source, target):
        if source:
            target.append(self.delta)
            self.set_delta(source.pop(), False)

    def adjust(self):
        self.set_delta(tuple(f.value() for f in self.values))

    def set_delta(self, delta, remember=True):
        if not self.index or self.stop:
            return
        if remember:
            self.deltas.append(self.delta)
            self.forward.clear()
        for f, v in zip(self.values, delta):
            assign(f, v)
        self.delta = delta
        self.t = self.g.move_matrix(self.base, self.g.origin(self.a.volume.geometry), delta)
        self.loaded = None
        self.initial = self.base
        self.entries.setCurrentIndex(0)
        self.method = "手动微调"
        self.refresh()

    def settings(self):
        widths = tuple(f.value() for f in self.fields)
        return Display(
            self.index,
            self.mode.currentText(),
            self.alpha.value(),
            self.palette.currentText(),
            widths[:2],
            widths[2:],
            self.plane.currentIndex(),
        )

    def navigate(self, index):
        if self.kind.currentIndex() == 2:
            self.native_index = index
        else:
            self.index = index
        self.refresh()

    def world(self):
        if self.kind.currentIndex() == 2:
            return self.b.volume.geometry.world(self.native_index)
        return self.g.project_xyz(np.linalg.inv(self.t), self.a.volume.geometry.world(self.index))

    def projected(self, t, native=False, points=None):
        out = []
        for p in self.points() if points is None else points:
            if p.series != self.b.key:
                continue
            pos = np.array(p.xyz) if native else self.g.project_xyz(t, p.xyz)
            if native or self.a.volume.geometry.index(pos) is not None:
                out.append((p.name, pos))
        return out

    def refresh(self, *args):
        a, b = self.a, self.b
        e = self.loaded
        native = self.kind.currentIndex() == 2
        complete = bool(a and b and a.volume and b.volume)
        visible = bool(b and b.volume and (complete or native))
        work = bool(complete and not native and self.stop is None)
        live = bool(work and self.active and e == self.active)
        frozen = bool(e and e.action == "FREEZE")
        revoked = bool(
            e
            and any(
                r.action == "REVOKE" and r.previous == (e.previous if frozen else e.number)
                for r in self.win.session.fusion.history
            )
        )
        self.percent.setText(f"{self.alpha.value()}%")
        distances = self.g.residuals(self.t, self.pairs)
        details = (
            "独立核对未测量"
            if not distances
            else f"核对 {len(distances)} 对  ·  最大 {max(distances):.2f} mm"
        )
        self.errors.setText(f"求解 {len(self.pairs)-len(distances)} 对    /    {details}")
        self.errors.setToolTip(
            "\n".join(f"核对 {i+1}   {x:.3f} mm" for i, x in enumerate(distances))
        )
        editable = bool(complete and not self.stop and (not e or e.action == "DRAFT"))
        self.point_role.setEnabled(editable and self.first is None)
        self.capture.setText(
            "开始配对"
            if not self.first
            else "记录移动点" if self.first[1] is None else "记录参考点"
        )
        self.capture.setEnabled(editable and (not self.first or native == (self.first[1] is None)))
        self.discard.setEnabled(editable and bool(self.first or self.pairs))
        self.discard.setText("放弃配对" if self.first else "移除末对")
        self.fit.setEnabled(
            editable and work and not self.first and len(self.pairs) - len(distances) >= 3
        )
        self.viewer.setVisible(visible)
        self.empty.setVisible(not visible)
        self.empty.setText(
            "影像副本缺失或已改变，请恢复后重开。"
            if b
            else "从「添加影像」选择另一份序列开始配准。"
        )
        self.kind.setEnabled(complete)
        self.plane.setEnabled(work and self.kind.currentIndex() == 1)
        self.controls.setEnabled(visible)
        self.auto.setEnabled(work and not frozen)
        self.cancel.setEnabled(bool(self.stop))
        for w in self.values + [self.zero]:
            w.setEnabled(work and not frozen)
        self.undo.setEnabled(work and bool(self.deltas))
        self.redo.setEnabled(work and bool(self.forward))
        for w in [self.entries, self.mov, self.ref, self.orig, self.add]:
            w.setEnabled(self.stop is None and (w != self.add or bool(self.win.session.project)))
        allow = bool(work and self.win.session.project)
        for w in [self.accept, self.draft, self.reject]:
            w.setEnabled(allow and editable and not self.first)
        self.mark.setEnabled(
            bool(visible and self.win.session.project and not frozen and (native or live))
        )
        self.correct.setEnabled(self.mark.isEnabled())
        self.find.setEnabled(
            bool(
                visible
                and b.modality == "CT"
                and not frozen
                and self.stop is None
                and not self.first
            )
        )
        self.active_button.setEnabled(bool(work and self.active))
        self.freeze.setEnabled(live and self.win.session.project is not None)
        self.revoke.setEnabled(live and self.win.session.project is not None)
        self.use.setEnabled(bool(live and a.key == "MR0"))
        self.export.setEnabled(frozen and not revoked and complete)
        self.tip.setText(
            "保存示例项目后可以复核、采用和冻结。"
            if not self.win.session.project
            else (
                "仅保存原图研究标记，切换三切面后核对配准。"
                if native
                else (
                    "生效版可用于联合复核。调整任意参数即产生新候选。"
                    if live
                    else (
                        "历史快照只读。可从「初始位置」重新开始。"
                        if frozen
                        else "候选仅在本页预览。请检查多层面及局部覆盖，禁止用于临床。"
                    )
                )
            )
        )
        self.status.setText(
            ("当前生效  #" + str(self.active.number)) if self.active else "尚无生效配准"
        )
        self.state.setStyleSheet(ACCENT if live else GOLD)
        self.state.setText(
            "独立原图"
            if native
            else (
                "影像未就绪"
                if not visible
                else (
                    "生效版"
                    if live
                    else (
                        "历史 · 已撤销"
                        if revoked
                        else (
                            "快照 · 只读"
                            if frozen
                            else (
                                f"{DECISION[e.action]} · 历史"
                                if e
                                else "候选预览   /   " + self.method
                            )
                        )
                    )
                )
            )
        )
        self.coords.clear()
        self.record_text.clear()
        if e:
            stale = frozen and (not self.active or e.previous != self.active.number)
            self.record_text.setText(
                (
                    f"#{e.number}   {e.author}   ·   {e.method}   ·   "
                    + ("旧版判断待复核   ·   " if stale else "")
                    + e.note
                )[:180]
            )
            self.record_text.setToolTip(e.note)
        elif self.index:
            self.record_text.setText(
                "原图标记随变换投影。手动调整后需重新核对。"
                if not native
                else "原图浏览未使用任何配准。"
            )
        if not visible:
            return
        view = self.settings()
        if native:
            view = replace(view, index=self.native_index)
        self.viewer.paint(self.kind.currentText(), view, self.t, self.projected(self.t, native))
        pos = self.world()
        ijk = b.volume.geometry.index(pos)
        val = "无覆盖" if ijk is None else f"{ijk}   {b.volume.pixels[ijk]:.1f} {b.unit or '灰度'}"
        msg = f"{b.modality}   {val}"
        if not native:
            msg = f"MRI   {self.index}   {a.volume.pixels[self.index]:.1f}     /    " + msg
        self.coords.setText(msg)
        self.coords.setToolTip("移动原空间 RAS mm    " + ",  ".join(f"{x:.3f}" for x in pos))

    def start(self):
        if self.stop:
            return
        self.serial += 1
        token = self.serial
        stop = self.stop = Event()
        self.bar.setValue(0)
        self.bar.show()
        self.refresh()
        initial = self.t.copy()
        request = self.executor.submit(
            self.g.register,
            self.a.volume,
            self.b.volume,
            initial,
            stop,
            lambda value: self.progress.emit(token, value),
        )
        request.add_done_callback(lambda f: self.finished.emit(token, (f, initial)))

    def update_progress(self, seq, value):
        if self.serial == seq and self.stop:
            self.bar.setValue(value)

    def cancel_job(self):
        self.serial += 1
        if self.stop:
            self.stop.set()
            self.stop = None
            self.bar.hide()
            self.win.statusBar().showMessage("已取消本次求解，未更改生效版。", 4500)
            if self.win.session is self.session:
                self.refresh()

    def solved(self, seq, data):
        if self.serial != seq or not self.stop:
            return
        self.stop = None
        self.bar.hide()
        f, initial = data
        try:
            pose = f.result()
        except Exception as exc:
            self.refresh()
            self.win.report(exc)
            return
        pairs = self.pairs
        self.reset_pose()
        self.pairs = pairs
        self.base = self.t = pose
        self.method = "自动刚性 · 互信息"
        self.initial = initial
        self.refresh()
        self.win.statusBar().showMessage("配准计算完成，候选仅供核对。", 6000)

    def shutdown(self):
        self.cancel_job()
        self.executor.shutdown(wait=True, cancel_futures=True)

    def write(self, action):
        active = self.active
        f = self.win.session.fusion
        summary = f"{description(self.b)} → {description(self.a)}\n"
        if active:
            n = sum(p.series == self.b.key for p in f.markers)
            k = sum(e.action == "FREEZE" and e.previous == active.number for e in f.history)
            summary += f"当前生效 #{active.number}。该版涉及 {n} 个原图标记、{k} 份快照。"
            if action in ("ACCEPT", "REVOKE"):
                summary += "投影会更新或移除，原快照保留，旧判断需重新复核。"
        else:
            summary += "尚无生效版。当前研究预览未经临床验证。"
        summary += "\n" + self.errors.text()
        answer = decision(self, action, summary)
        if not answer:
            return
        author, note, checks = answer
        view = self.settings()
        job = partial(
            self.g.record,
            self.win.session,
            self.a.key,
            self.b.key,
            action,
            self.t.copy(),
            self.method,
            view,
            author,
            note,
            checks,
            self.initial.copy(),
            tuple(self.pairs),
        )

        def done(s):
            self.win.session = self.session = s
            self.active = s.fusion.active(self.a.key, self.b.key)
            self.fill_history()
            prior = self.win.current_overlay
            if (
                action in ("REVOKE", "ACCEPT")
                and prior
                and self.a.key == "MR0"
                and prior[1].key == self.b.key
            ):
                self.win.clear_overlay()
            if action == "DRAFT":
                self.set_pose(s.fusion.history[-1])
            else:
                self.show_active()
            if action == "ACCEPT" and self.a.key == "MR0":
                self.apply_active(False)
            self.win.statusBar().showMessage(
                f"{DECISION[action]}完成   ·   记录 #{len(s.fusion.history)}", 6000
            )

        self.win.submit("正在校验影像并记录决定…", job, done)

    def apply_active(self, jump=True):
        if self.active is None or self.loaded != self.active or self.a.key != "MR0":
            return
        v = self.settings()
        points = self.projected(self.active.matrix)
        ov = Overlay(self.b.volume, self.active.matrix, v, points)
        self.win.install_overlay(ov, self.b, self.active.number, points)
        if jump is not False:
            self.win.move_to(self.index)
            self.win.tabs.setCurrentIndex(0)
            mark = self.markers.currentData()
            signal = self.win.signal_panel
            if mark and mark.channel and signal.r:
                for i in range(1, signal.linked.count()):
                    if signal.linked.itemText(i) == f"{mark.channel}    /    {mark.name}":
                        signal.linked.setCurrentIndex(i)
                        signal.follow_marker(i)
                        break

    def search_ct(self):
        b = self.b
        value, ok = QInputDialog.getDouble(
            self,
            "CT 高亮连通区域",
            f"仅供逐个核对，不能自动判定电极。阈值单位为 {b.unit or '原始灰度'}",
            2500.0 if b.volume.synthetic else b.volume.limits[1],
            -1e8,
            1e8,
            2,
        )
        if not ok:
            return

        def show(items):
            if not items:
                self.win.statusBar().showMessage("没有至少两个相邻体素的候选区域。", 6000)
                return
            names = [
                f"{i+1:03}    {n} 体素   /   RAS  " + ", ".join(f"{v:.2f}" for v in xyz)
                for i, (xyz, n) in enumerate(items)
            ]
            choice, ok = QInputDialog.getItem(
                self,
                "核对高亮区域",
                "选择区域以查看原图，核对后用「原图标记」保存。",
                names,
                0,
                False,
            )
            if ok:
                xyz, _ = items[names.index(choice)]
                self.native_index = b.volume.geometry.index(xyz)
                self.kind.setCurrentIndex(2)
                self.refresh()

        self.win.submit("正在提取高亮区域…", partial(self.g.candidates, b.volume, value), show)

    def revise_mark(self):
        from .image_dialogs import correct_point

        if not self.mark.isEnabled() or not self.win.session.project or not self.b:
            return
        old = self.markers.currentData()
        result = correct_point(self, old, self.world())
        if not result:
            return

        def done(s):
            self.win.session = self.session = s
            self.win.clear_overlay()
            self.fill_markers()
            self.refresh()
            if self.loaded and self.loaded == self.active and self.a and self.a.key == "MR0":
                self.apply_active(False)

        self.win.submit(
            "核对原图标记修订…", partial(self.g.change_marker, self.win.session, old, *result), done
        )

    def add_mark(self):
        pos = self.world()
        if self.b.volume.geometry.index(pos) is None:
            self.win.report(Problem("当前十字线不在移动影像覆盖范围内。"))
            return
        result = point_dialog(self, self.b, self.win.session.recording, pos)
        if not result:
            return

        def done(s):
            self.win.session = self.session = s
            self.fill_markers()
            self.markers.setCurrentIndex(self.markers.count() - 1)
            self.refresh()
            if self.active and self.loaded == self.active and self.a and self.a.key == "MR0":
                self.apply_active(False)

        self.win.submit(
            "核对标记归属…", partial(self.g.mark, self.win.session, self.b.key, pos, *result), done
        )

    def go_point(self, i):
        p = self.markers.itemData(i)
        if not p or not self.b or not self.b.volume:
            return
        if self.kind.currentIndex() == 2:
            pos = self.b.volume.geometry.index(p.xyz)
        else:
            pos = self.a.volume.geometry.index(self.g.project_xyz(self.t, p.xyz))
        if pos is not None:
            self.navigate(pos)
        else:
            self.win.statusBar().showMessage("标记不在参考视野内，请切换至原图。", 5000)

    def export_snapshot(self):
        e = self.loaded
        path, _ = QFileDialog.getSaveFileName(
            self, "选择全新的研究摘要文件", f"fusion-{e.number:03}.json", "JSON (*.json)"
        )
        if path:
            self.win.submit(
                "核对影像与历史版本…",
                partial(self.g.export_fusion, self.win.session, e, Path(path)),
                lambda d: self.win.statusBar().showMessage(
                    "已导出历史快照" if d["historical"] else "已导出当前快照", 5000
                ),
            )
