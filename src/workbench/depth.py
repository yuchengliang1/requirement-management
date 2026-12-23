"""A5. Versioned CT/SEEG workspace. Historical replay stays inside this page."""

from functools import partial
from pathlib import Path
from dataclasses import replace
import numpy as np
from PySide6.QtCore import Qt, Signal, QSignalBlocker
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QScrollArea,
    QLabel,
    QComboBox,
    QSplitter,
    QSlider,
    QSizePolicy,
    QListWidget,
    QFileDialog,
    QInputDialog,
    QMessageBox,
)
from platform_core.electrodes import Settings, Contact
from platform_core.fusion import Display
from platform_core.models import Problem
from visualization.overlay import Overlay
from visualization.analysis import Analysis
from .ui import button, label, row
from .fusion_views import Inspection
from .decisions import editor
from .shaft_dialog import ShaftDialog, proposed, reason, TEAL, NOTE, number


def menu(items=()):
    c = QComboBox()
    c.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    c.setMinimumContentsLength(3)
    for t, k in items:
        c.addItem(t, k)
    return c


def wrap(t, style=NOTE):
    x = label(t, style)
    x.setWordWrap(True)
    x.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    return x


def action(title, fn, style=None):
    b = button(title, style=style)
    b.clicked.connect(lambda _: fn())
    return b


def select(box, key):
    i = box.findData(key)
    if i >= 0:
        box.setCurrentIndex(i)


def textline(style=NOTE):
    x = label("", style)
    x.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    return x


class DepthPage(QWidget):
    ready = Signal(int, object)

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.g = win.projects
        self.ready.connect(self.finish, Qt.QueuedConnection)
        self.seq = 0
        self.s = None
        self.task = None
        self.closed = False
        self.build_controls()
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 5, 6, 5)
        root.setSpacing(6)
        self.setStyleSheet(
            "QPushButton{padding:5px 9px} QListWidget{background:#0a121e;border:1px solid #26394c;border-radius:4px} QListWidget::item{padding:5px 4px} QListWidget::item:selected{background:#184947;color:#97f2df}"
        )
        self.banner = textline(TEAL)
        self.demo = action("新建电极示例", self.example, "link")
        self.history = menu()
        self.history.activated.connect(self.replay)
        self.back = action("返回当前", self.bind_current)
        self.publish = action("导出报告", self.export)
        top = row(self.banner, self.demo, self.history, self.back, self.publish)
        top.setStretch(0, 4)
        top.setStretch(2, 3)
        root.addLayout(top)
        self.viewer = Inspection()
        self.viewer.changed.connect(self.navigate)
        self.view = menu([("CT 原图", "native"), ("MRI 融合", "blend"), ("同层对照", "compare")])
        self.view.activated.connect(self.jump)
        self.axis = menu([("轴位", 0), ("冠状位", 1), ("矢状位", 2)])
        self.axis.activated.connect(self.paint)
        self.cursor = textline()
        self.anchor1 = action("取首点", lambda: self.anchor(0))
        self.anchor2 = action("取末点", lambda: self.anchor(1))
        self.reset_anchors = action("清除", self.clear_anchors, "link")
        self.to3d = action("三维查看 →", self.to_surface)
        tools = row(
            self.view,
            self.axis,
            self.cursor,
            self.anchor1,
            self.anchor2,
            self.reset_anchors,
            self.to3d,
        )
        tools.setStretch(0, 1)
        tools.setStretch(1, 1)
        tools.setStretch(2, 4)
        root.addLayout(tools)
        split = QSplitter(Qt.Vertical)
        split.setChildrenCollapsible(False)
        split.addWidget(self.viewer)
        bottom = QWidget()
        section = QVBoxLayout(bottom)
        section.setContentsMargins(0, 4, 0, 0)
        section.setSpacing(5)
        self.derivation = menu()
        self.derivation.activated.connect(self.pick_pair)
        self.chart = menu([("波形", 0), ("功率谱", 1), ("时频图", 2)])
        self.chart.activated.connect(self.render)
        self.seconds = menu([(f"{i} s", i) for i in [1, 2, 5, 10]])
        self.seconds.setCurrentIndex(1)
        self.seconds.activated.connect(self.resize_time)
        self.gain = menu([(f"{i} µV / 行", i) for i in [50, 100, 200, 500, 1000]])
        self.gain.setCurrentIndex(1)
        self.gain.activated.connect(self.render)
        self.epoch = menu()
        self.epoch.activated.connect(self.pick_event)
        self.capture = action("冻结联合快照", self.freeze, "primary")
        line = row(
            label("导联", TEAL),
            self.derivation,
            self.chart,
            self.seconds,
            self.gain,
            self.epoch,
            self.capture,
        )
        for i, k in [(1, 24), (2, 17), (3, 12), (4, 21), (5, 39)]:
            line.setStretch(i, k)
        section.addLayout(line)
        self.plots = Analysis()
        self.plots.waves.marked.connect(self.marked)
        section.addWidget(self.plots, 1)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.valueChanged.connect(self.move_time)
        self.clock = label("", NOTE)
        self.scan = action("振幅候选", self.find_peaks)
        self.add_event = action("＋ 事件", self.add)
        section.addLayout(
            row(
                action("‹", lambda: self.skip(-1)),
                self.slider,
                action("›", lambda: self.skip(1)),
                self.clock,
                self.scan,
                self.add_event,
            )
        )
        self.info = textline()
        section.addWidget(self.info)
        split.addWidget(bottom)
        split.setSizes([400, 320])
        root.addWidget(split, 1)
        self.clear_project()

    def build_controls(self):
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setMinimumWidth(242)
        self.controls = QWidget()
        self.controls.setMinimumWidth(229)
        self.controls.setStyleSheet(
            "QPushButton{padding:5px 7px} QListWidget{border:1px solid #273a50;background:#0c1623} QListWidget::item{padding:5px 2px} QListWidget::item:selected{background:#164541;color:#93edd6}"
        )
        l = QVBoxLayout(self.controls)
        l.setContentsMargins(10, 10, 10, 10)
        l.setSpacing(8)
        self.series = menu()
        self.series.activated.connect(self.switch_series)
        self.shaft = menu()
        self.shaft.activated.connect(self.switch_shaft)
        self.propose = action("提取候选", self.detect, "primary")
        self.manual = action("手工建模", self.create)
        self.edit = action("修订", self.change)
        self.retire = action("撤回", self.withdraw)
        self.versions = action("版本", self.versions_dialog, "link")
        self.meta = wrap("")
        l.addWidget(label("原始 CT", TEAL))
        l.addWidget(self.series)
        l.addLayout(row(self.propose, self.manual))
        l.addWidget(self.shaft)
        l.addLayout(row(self.edit, self.retire, self.versions))
        l.addWidget(self.meta)
        self.contacts = QListWidget()
        self.contacts.setMinimumHeight(122)
        self.contacts.setMaximumHeight(260)
        self.contacts.itemClicked.connect(self.pick_contact)
        l.addLayout(row(label("触点   /   EDF 通道", TEAL), None, label("间距 mm", NOTE)))
        l.addWidget(self.contacts, 1)
        self.mapping = wrap("")
        l.addWidget(self.mapping)
        self.montage = menu(
            [("相邻双极", "bipolar"), ("原始单通道", "raw"), ("本电极平均参考", "average")]
        )
        self.montage.activated.connect(self.set_montage)
        self.hp = number(0, 1000, 0, 1)
        self.lp = number(0, 4000, 0, 1)
        self.notch = menu([("关", 0), ("50 Hz", 50), ("60 Hz", 60)])
        self.hp.valueChanged.connect(self.filters)
        self.lp.valueChanged.connect(self.filters)
        self.notch.activated.connect(self.filters)
        self.thresh = number(1, 100, 6, 1)
        self.reset = action("还原", self.reset_filter, "link")
        l.addLayout(row(label("信号处理", TEAL), None, self.reset))
        l.addWidget(self.montage)
        l.addLayout(row(label("高通 Hz", NOTE), label("低通 Hz", NOTE)))
        l.addLayout(row(self.hp, self.lp))
        l.addLayout(row(label("陷波", NOTE), self.notch))
        l.addLayout(row(label("候选阈值 × MADσ", NOTE), self.thresh))
        l.addWidget(wrap("0 表示关闭。设置仅用于本页分析。波形上拖动可划选时间区间。"))
        self.scroll.setWidget(self.controls)

    def clear_project(self):
        self.seq += 1
        if self.task:
            self.task.cancel()
            self.task = None
        self.s = self.a = self.layer = self.item = self.trace = self.reg = self.event = None
        self.pair = ()
        self.span = None
        self.viewer.setup(None, None)
        self.plots.clear_data()
        self.clear_anchors()
        self.contacts.clear()
        for c in (self.series, self.shaft, self.derivation, self.epoch, self.history):
            c.clear()
        self.clock.clear()
        self.cursor.clear()
        self.info.clear()
        self.meta.clear()
        self.mapping.clear()
        self.banner.clear()

    def example(self):
        if not self.win.region.allow_replace():
            return
        folder = QFileDialog.getExistingDirectory(self, "选择合成电极示例的父目录")
        if not folder:
            return

        def done(s):
            self.win.display(s)
            self.win.tabs.setCurrentWidget(self)

        self.win.submit(
            "生成两根电极、14 导和合成 CT…", partial(self.g.depth_example, Path(folder)), done
        )

    def bind_current(self):
        self.s = None
        self.bind(self.win.session)

    def bind(self, s):
        if not s or self.s is s:
            return
        self.clear_project()
        self.s = s
        self.fill_history()
        for b in s.fusion.series:
            if b.modality == "CT" and b.volume:
                self.series.addItem(f"{b.name}  /  {b.exam}", b.key)
        if s.lab.live():
            select(self.series, s.lab.live()[0].series)
        self.set_settings(Settings())
        self.chart.setCurrentIndex(0)
        self.seconds.setCurrentIndex(1)
        self.switch_series()

    def fill_history(self):
        self.history.clear()
        self.history.addItem("联合复核历史…", 0)
        for v in reversed(self.s.lab.reviews):
            self.history.addItem(
                f"#{v.number:02}  {v.event}   {self.g.joint_status(self.s,v)} · {v.decision}",
                v.number,
            )

    def switch_series(self, *_):
        self.idx = None
        self.layer = self.s.fusion.get(self.series.currentData())
        self.clear_anchors()
        self.shaft.clear()
        if self.layer:
            for a in self.s.lab.live():
                if a.series == self.layer.key:
                    self.shaft.addItem(f"{a.code}   /   {a.model}   ·   #{a.number}", a.number)
        self.switch_shaft()

    def switch_shaft(self, *_):
        i = self.shaft.currentData()
        self.a = self.s.lab.shafts[i - 1] if i else None
        self.reg = self.s.fusion.active("MR0", self.layer.key) if self.layer else None
        self.event = self.span = None
        self.present()
        self.fill_events()
        self.fill_pairs()
        if self.a and self.epoch.count() > 1:
            for j in range(1, self.epoch.count()):
                e = self.epoch.itemData(j)
                if self.match(e):
                    self.epoch.setCurrentIndex(j)
                    self.pick_event(j)
                    return
        self.at(0)

    def present(self):
        a, s, b = self.a, self.s, self.layer
        frozen = bool(self.item)
        self.controls.setEnabled(not frozen)
        self.back.setEnabled(frozen)
        self.publish.setEnabled(frozen and self.item.decision != "待定")
        self.series.setEnabled(bool(b))
        for w in (self.propose, self.manual, self.anchor1, self.anchor2, self.reset_anchors):
            w.setEnabled(bool(s.project and b and not frozen))
        self.edit.setEnabled(bool(a))
        self.retire.setEnabled(bool(a))
        self.versions.setEnabled(bool(s.lab.shafts))
        for w in (self.montage, self.seconds, self.epoch, self.derivation, self.slider):
            w.setEnabled(bool(a and s.recording and not frozen))
        self.capture.setEnabled(False)
        self.scan.setEnabled(False)
        self.add_event.setEnabled(False)
        self.contacts.clear()
        self.mapping.clear()
        self.meta.clear()
        self.viewer.setup(s.volume, b.volume if b else None)
        self.viewer.setVisible(bool(b))
        if not b:
            self.cursor.clear()
        self.view.setCurrentIndex(1 if self.reg else 0)
        self.view.setEnabled(bool(b and self.reg))
        self.to3d.setEnabled(bool(a and self.reg and not frozen))
        self.idx = b.volume.geometry.center if b else None
        self.banner.setStyleSheet(TEAL)
        self.banner.setToolTip("")
        if not a:
            self.banner.setText(
                "先保存项目，或新建电极示例"
                if not s.project
                else "请先添加 CT" if not b else "从原 CT 提取候选，或取首末点后手工建模"
            )
            self.meta.setText("没有已保存电极。可在切面点击选点。")
            return
        gaps, dev, ok, diff = self.g.shaft_metrics(a.contacts, a.pitch)
        self.meta.setText(
            f"{len(a.contacts)} 个触点   ·   标称 {a.pitch:g} mm\n最大轴偏 {dev:.2f} mm   /   间距差 {diff:.2f}"
        )
        for i, c in enumerate(a.contacts):
            gap = f"{gaps[i-1]:.2f}" if i else "—"
            self.contacts.addItem(
                f" {a.name(i)}    /    {('排除' if c.excluded else c.channel or '未绑定'):<9}   {gap}"
            )
            self.contacts.item(i).setToolTip("CT RAS  " + ", ".join(f"{x:.3f}" for x in c.xyz))
        if frozen:
            it = self.item
            self.banner.setStyleSheet("color:#ffcc83;font-weight:bold")
            self.banner.setText(
                f"只读 #{it.number}   ·   {self.g.joint_status(s,it)}   /   {it.decision}   ·   配准 #{self.reg.number}"
            )
            self.banner.setToolTip(f"{it.operator}   {it.stamp}\n{it.reason}")
        else:
            ref = (
                f"主 MRI  ·  配准 #{self.reg.number}" if self.reg else "原始 CT   ·   尚未采用配准"
            )
            self.banner.setText(f"电极 {a.code}     /     {ref}")

    def settings(self):
        return Settings(
            self.montage.currentData(), self.hp.value(), self.lp.value(), self.notch.currentData()
        )

    def set_settings(self, p):
        with QSignalBlocker(self.hp), QSignalBlocker(self.lp):
            self.hp.setValue(p.highpass)
            self.lp.setValue(p.lowpass)
        select(self.montage, p.montage)
        select(self.notch, p.notch)

    def reset_filter(self):
        self.set_settings(Settings(self.montage.currentData()))
        self.filters()

    def filters(self, *_):
        self.at(self.slider.value())

    def set_montage(self, *_):
        self.event = self.span = None
        self.epoch.setCurrentIndex(0)
        self.fill_pairs()
        self.filters()

    def fill_pairs(self, chosen=None):
        self.derivation.clear()
        if self.a:
            for pair in self.g.pairs(self.a, self.montage.currentData()):
                self.derivation.addItem("−".join(self.a.name(i) for i in pair), pair)
                if pair == chosen:
                    self.derivation.setCurrentIndex(self.derivation.count() - 1)
        self.pair = self.derivation.currentData() or ()
        self.jump()

    def pick_pair(self, *_):
        self.pair = self.derivation.currentData() or ()
        if (
            self.event
            and self.event.channels
            and self.g.trace_channels(self.a, self.pair) != self.event.channels
        ):
            self.event = self.span = None
            self.epoch.setCurrentIndex(0)
        self.jump()
        self.render()

    def pick_contact(self, item):
        i = self.contacts.row(item)
        if not self.a or self.item:
            return
        options = [k for k in range(self.derivation.count()) if i in self.derivation.itemData(k)]
        if options:
            self.derivation.setCurrentIndex(options[0] if len(options) == 1 else options[-1])
            self.pick_pair()
        self.jump(i=i)

    def jump(self, *_, i=None):
        if not self.layer:
            return
        self.axis.setEnabled(self.view.currentData() == "compare")
        selected = self.pair or ((0,) if self.a else ())
        if self.a:
            i = selected[0] if i is None else i
            self.contacts.setCurrentRow(i)
            self.contacts.scrollToItem(self.contacts.item(i))
            for j, c in enumerate(self.a.contacts):
                self.contacts.item(j).setForeground(
                    QColor("#70ebd6" if j in self.pair else "#9eafc4")
                )
            self.mapping.setText(
                "  −  ".join(self.g.trace_channels(self.a, self.pair))
                if self.pair
                else "暂无可用导联"
            )
            xyz = self.a.contacts[i].xyz
        else:
            xyz = self.layer.volume.geometry.world(self.layer.volume.geometry.center)
        if self.view.currentIndex() and self.reg:
            idx = self.s.volume.geometry.index(self.g.project_xyz(self.reg.matrix, xyz))
            if idx is None:
                self.view.setCurrentIndex(0)
                self.win.statusBar().showMessage("触点超出 MRI 视野，已切回 CT 原图。", 5000)
                idx = self.layer.volume.geometry.index(xyz)
        else:
            idx = self.layer.volume.geometry.index(xyz)
        self.navigate(idx)

    def navigate(self, idx):
        self.idx = idx
        self.paint()

    def native_world(self):
        if self.view.currentIndex() == 0:
            return tuple(self.layer.volume.geometry.world(self.idx).tolist())
        return tuple(
            self.g.project_xyz(
                np.linalg.inv(self.reg.matrix), self.s.volume.geometry.world(self.idx)
            ).tolist()
        )

    def points(self, native):
        out = []
        if self.a:
            for i, p in enumerate(self.a.contacts):
                pos = np.asarray(p.xyz) if native else self.g.project_xyz(self.reg.matrix, p.xyz)
                if native or self.s.volume.geometry.index(pos) is not None:
                    out.append((("•" if i in self.pair else "") + self.a.name(i), pos))
        return out

    def paint(self, *_):
        if not self.layer or self.idx is None:
            return
        native = self.view.currentIndex() == 0
        a = self.s.volume
        b = self.layer.volume
        lo, hi = a.limits if a else (0, 1)
        lower, upper = b.limits
        if b.synthetic:
            upper = 3100
        settings = Display(
            self.idx,
            "融合",
            62,
            "琥珀",
            (hi - lo, (hi + lo) / 2),
            (upper - lower, (upper + lower) / 2),
            self.axis.currentIndex(),
        )
        points = self.points(native)
        for n, p in enumerate(self.anchors):
            if p is not None:
                points.append(
                    (
                        "S" if n == 0 else "E",
                        np.array(p) if native else self.g.project_xyz(self.reg.matrix, p),
                    )
                )
        self.viewer.paint(
            ("原图", "三切面", "对照")[self.view.currentIndex()],
            settings,
            np.eye(4) if native else self.reg.matrix,
            points,
        )
        self.cursor.setText("CT  " + "   ".join(f"{x:+.1f}" for x in self.native_world()) + "  mm")
        self.cursor.setToolTip(self.cursor.text())

    def anchor(self, i):
        p = self.native_world()
        if self.layer.volume.geometry.index(p) is None:
            self.win.report(Problem("十字线超出 CT 覆盖。"))
            return
        self.anchors[i] = p
        (self.anchor1, self.anchor2)[i].setText(("首点 ✓", "末点 ✓")[i])
        self.paint()

    def clear_anchors(self):
        self.anchors = [None, None]
        self.anchor1.setText("取首点")
        self.anchor2.setText("取末点")
        if self.layer:
            self.paint()

    def fill_events(self):
        self.epoch.clear()
        self.epoch.addItem("选择事件…", None)
        if self.a and self.s.recording:
            channels = {c.channel for c in self.a.contacts if c.channel}
            for e in self.s.events:
                if not e.channels or set(e.channels) <= channels:
                    self.epoch.addItem(
                        f"{e.key}  {e.start/self.s.recording.rate:.3f}s  ·  {e.label}", e
                    )

    def match(self, e):
        if not e.channels:
            return None
        mode = "bipolar" if len(e.channels) == 2 else "raw"
        for p in self.g.pairs(self.a, mode):
            if self.g.trace_channels(self.a, p) == e.channels:
                return p
        return None

    def pick_event(self, i):
        self.event = e = self.epoch.itemData(i)
        self.span = (e.start, e.end) if e else None
        if not e:
            self.render()
            return
        if e.channels:
            pair = self.match(e)
            if not pair:
                self.event = self.span = None
                self.epoch.setCurrentIndex(0)
                self.win.report(Problem("当前导联顺序、坏道状态或通道映射不匹配。"))
                self.render()
                return
            select(self.montage, "bipolar" if len(pair) == 2 else "raw")
            self.fill_pairs(pair)
        self.resize_time()

    def resize_time(self, *_):
        if self.s.recording:
            n = round(self.s.recording.rate * self.seconds.currentData())
            mid = sum(self.span) // 2 if self.span else self.slider.value() + n // 2
            self.at(mid - n // 2)

    def skip(self, sign):
        if self.trace and not self.item:
            self.at(self.trace.start + sign * (self.trace.end - self.trace.start))

    def move_time(self, value):
        if not self.item:
            self.at(value)

    def at(self, start):
        self.seq += 1
        self.trace = None
        self.plots.clear_data()
        self.capture.setEnabled(False)
        self.add_event.setEnabled(False)
        self.scan.setEnabled(False)
        self.clock.clear()
        if self.task:
            self.task.cancel()
            self.task = None
        r = self.s.recording
        if not r or not self.a or not self.pair:
            self.info.setText("请为电极配置 EDF 通道并选取有效导联。无配准时仍可在 CT 上管理触点。")
            return
        n = min(round(r.rate * self.seconds.currentData()), r.count)
        start = max(0, min(int(start), r.count - n))
        with QSignalBlocker(self.slider):
            self.slider.setRange(0, r.count - n)
            self.slider.setPageStep(n)
            self.slider.setValue(start)
        self.clock.setText(f"{start/r.rate:.3f} – {(start+n)/r.rate:.3f} s")
        self.info.setText("正在加载信号…")
        seq = self.seq
        self.task = self.win.pool.submit(
            self.g.read_traces, self.s, self.a, self.settings(), start, start + n
        )
        self.task.add_done_callback(lambda f: self.ready.emit(seq, f))

    def finish(self, seq, future):
        if seq != self.seq:
            return
        self.task = None
        try:
            self.trace = future.result()
        except Exception as exc:
            self.info.setText(
                str(exc) if isinstance(exc, Problem) else "信号读取失败，请重新打开项目。"
            )
            return
        self.render()

    def render(self, *_):
        t = self.trace
        if not t or self.pair not in t.pairs:
            return
        j = t.pairs.index(self.pair)
        self.plots.setCurrentIndex(self.chart.currentIndex())
        result = self.g.frequency(t.values[j], t.rate) if self.chart.currentIndex() else None
        self.plots.draw(t, j, self.span, self.gain.currentData(), result)
        ok = bool(
            self.event
            and t.start <= self.event.start < self.event.end <= t.end
            and (
                not self.event.channels
                or self.g.trace_channels(self.a, self.pair) == self.event.channels
            )
        )
        self.capture.setEnabled(bool(not self.item and self.reg and ok))
        self.add_event.setEnabled(not self.item)
        self.scan.setEnabled(not self.item)
        if self.item:
            title = f"冻结区间 [{self.item.start}, {self.item.end})   ·   {self.item.operator}   /   {self.item.reason}"
        elif self.event:
            title = f"{self.event.rev}   [{self.event.start}, {self.event.end})" + (
                "   ·   请检查对应导联和窗口" if not ok else ""
            )
        elif self.span:
            title = f"划选  [{self.span[0]}, {self.span[1]})   ·   点击「＋ 事件」确认"
        else:
            title = "拖动波形选择区间"
        peak = f"频谱峰值 {result[0][np.argmax(result[1])]:.2f} Hz   /   " if result else ""
        self.info.setText(
            f"{t.names[j]}    /    峰峰值 {np.ptp(t.values[j]):.1f} µV    /    " + peak + title
        )
        self.info.setToolTip(self.info.text())

    def marked(self, a, b):
        if not self.item:
            self.event = None
            self.span = (a, b)
            self.epoch.setCurrentIndex(0)
        self.render()

    def find_peaks(self):
        t = self.trace
        peaks = self.g.outliers(t.values[t.pairs.index(self.pair)], t.rate, self.thresh.value())
        if not peaks:
            self.win.statusBar().showMessage("当前窗口没有超过阈值的振幅候选。", 6000)
            return
        items = [
            f"{i+1:02d}    {(k+t.start)/t.rate:.5f} s    {z:.1f} × MADσ"
            for i, (k, z) in enumerate(peaks)
        ]
        v, ok = QInputDialog.getItem(
            self, "振幅离群点 · 需人工确认", "只标出候选窗口，不自动添加事件", items, 0, False
        )
        if ok:
            k = peaks[items.index(v)][0] + t.start
            h = max(1, round(t.rate * 0.05))
            self.chart.setCurrentIndex(0)
            self.marked(max(t.start, k - h), min(t.end, k + h))

    def add(self):
        t = self.trace
        args = editor(self, self.s.recording, self.span or (t.start, t.end), None)
        if not args:
            return

        def done(result):
            self.s, e = result
            self.win.signal_panel.updated(result)
            self.fill_events()
            self.epoch.setCurrentIndex(self.epoch.count() - 1)
            self.event = e
            self.span = (e.start, e.end)
            self.resize_time()

        self.win.submit(
            "保存当前导联事件…",
            partial(self.g.edit, self.s, None, *args, self.g.trace_channels(self.a, self.pair)),
            done,
        )

    def freeze(self):
        args = reason(
            self,
            "冻结联合快照",
            f"{self.event.rev}     {self.derivation.currentText()}     CT → MRI #{self.reg.number}\n固定选中电极、通道映射、信号处理参数、完整事件和当前窗口。",
            True,
        )
        if not args:
            return

        def saved(result):
            self.s, it = result
            self.win.session = self.s
            self.fill_history()
            self.replay(1)

        t = self.trace
        self.win.submit(
            "校验并冻结联合证据…",
            partial(
                self.g.freeze_joint,
                self.s,
                self.a,
                self.event,
                self.pair,
                t.settings,
                t.start,
                t.end,
                *args,
            ),
            saved,
        )

    def replay(self, i):
        n = self.history.itemData(i)
        if not n:
            self.bind_current()
            return
        item = self.s.lab.reviews[n - 1]
        # Reset the selector before loading so a rejected replay cannot label live data.
        select(self.history, self.item.number if self.item else 0)

        def loaded(result):
            state, a, reg, points, t = result
            self.seq += 1
            self.item = item
            self.event = None
            self.span = (item.start, item.end)
            self.a = a
            self.reg = reg
            self.layer = self.s.fusion.get(a.series)
            self.anchors = [None, None]
            self.anchor1.setText("取首点")
            self.anchor2.setText("取末点")
            select(self.history, n)
            select(self.series, a.series)
            self.shaft.clear()
            self.shaft.addItem(f"{a.code}  /  {a.model}  ·  #{a.number}", a.number)
            self.present()
            self.epoch.clear()
            self.epoch.addItem(f"{item.event}  ·  {item.start/t.rate:.3f} s")
            self.set_settings(t.settings)
            self.fill_pairs(item.pair)
            self.trace = t
            self.chart.setCurrentIndex(0)
            select(self.seconds, round((t.end - t.start) / t.rate))
            with QSignalBlocker(self.slider):
                self.slider.setRange(0, self.s.recording.count - (t.end - t.start))
                self.slider.setValue(t.start)
            self.clock.setText(f"{t.start/t.rate:.3f} – {t.end/t.rate:.3f} s")
            self.render()

        self.win.submit(
            "正在核对历史版本及原始资产…", partial(self.g.replay_joint, self.s, item), loaded
        )

    def export(self):
        name, _ = QFileDialog.getSaveFileName(
            self,
            "导出受控研究资料，HTML 含波形与坐标",
            f"joint-{self.item.number:03}",
            "图文报告 (*.html);;数据摘要 (*.json)",
        )
        if name:
            self.win.submit(
                "核对快照并导出…",
                partial(self.g.export_joint, self.s, self.item, Path(name)),
                lambda _: self.win.statusBar().showMessage("已导出联合复核记录。", 6500),
            )

    def to_surface(self):
        if not self.a or not self.reg or self.item:
            return
        pts = self.points(False)
        if len(pts) != len(self.a.contacts):
            self.win.report(Problem("部分触点超出 MRI 视野，已阻止不完整的三维叠加。"))
            return
        win = self.win
        win.signal_panel.events.setCurrentRow(-1)
        win.marker(None)
        idx = win.session.volume.geometry.index(pts[self.pair[0] if self.pair else 0][1])
        ov = Overlay(
            self.layer.volume, self.reg.matrix, Display(idx, moving_levels=(3600.0, 1300.0)), pts
        )
        win.install_overlay(ov, self.layer, self.reg.number, pts)
        win.move_to(idx)
        win.tabs.setCurrentWidget(win.spatial)

    def versions_dialog(self):
        rows = [
            f"#{a.number}   {a.code}  ·  {a.model}   {len(a.contacts)} 点   {a.operator}   {a.stamp[:16]}  {a.reason}"
            for a in self.s.lab.shafts
        ]
        if rows:
            v, ok = QInputDialog.getItem(
                self, "电极修订历史", "选择修订可核对旧坐标和映射", rows, len(rows) - 1, False
            )
            if ok:
                a = self.s.lab.shafts[rows.index(v)]
                lines = [
                    f"{a.name(i)}    {p.channel or '—'}   "
                    + ",  ".join(f"{n:.2f}" for n in p.xyz)
                    + ("   排除" if p.excluded else "")
                    for i, p in enumerate(a.contacts)
                ]
                QMessageBox.information(
                    self,
                    "历史 · CT 原图 RAS mm",
                    ("已撤回\n" if a.retired else "") + "\n".join(lines),
                )

    def withdraw(self):
        a = self.a
        args = reason(self, "撤回电极", f"撤回 {a.code}。相关快照将标注待复核，旧修订保留。")
        if args:
            self.win.submit(
                "正在撤回…",
                partial(
                    self.g.save_shaft,
                    self.s,
                    a.code,
                    a.series,
                    a.model,
                    a.pitch,
                    a.contacts,
                    *args,
                    a.number,
                    True,
                ),
                self.saved,
            )

    def saved(self, result):
        s, a = result
        self.win.clear_overlay()
        self.win.session = s
        self.bind(s)
        select(self.series, a.series)
        self.switch_series()
        if not a.retired:
            select(self.shaft, a.number)
            self.switch_shaft()
        self.win.statusBar().showMessage(f"已保存电极修订 #{a.number}，旧快照保留原始依据。", 6000)

    def dialog(self, rows, pitch, old=None):
        d = ShaftDialog(self, rows, pitch, old)
        if old and self.pair:
            d.grid.selectRow(self.pair[0])

        def submit():
            if not d.exec():
                return
            try:
                # Preserve the edited draft on validation errors.
                self.g.preview_shaft(self.s, *d.params())
            except Problem as exc:
                self.win.report(exc)
                return False
            self.win.submit(
                "校验坐标、通道及原件…", partial(self.g.save_shaft, self.s, *d.params()), self.saved
            )
            return True

        while submit() is False:
            pass

    def change(self):
        self.dialog([(p, "已保存") for p in self.a.contacts], self.a.pitch, self.a)

    def create(self):
        if None in self.anchors:
            self.win.report(Problem("请在 CT 上点击并分别「取首点」与「取末点」，再手工建模。"))
            return
        count, ok = QInputDialog.getInt(
            self, "手工建模", "触点数量（按首末点线性插值，需逐个核对）", 7, 2, 64
        )
        if ok:
            x, y = self.anchors
            pitch = float(np.linalg.norm(np.subtract(x, y)) / (count - 1))
            try:
                self.dialog(self.g.suggest_contacts([], x, y, count, pitch), pitch)
            except Problem as exc:
                self.win.report(exc)

    def detect(self):
        if self.anchors.count(None) == 1:
            self.win.report(Problem("请补齐首末点，或清除已选点后搜索整个 CT。"))
            return
        anchors = tuple(self.anchors) if None not in self.anchors else ()
        p = proposed(self, bool(anchors), self.layer.volume.synthetic)
        if not p:
            return

        def done(groups):
            group = groups[0]
            if len(groups) > 1:
                labels = [
                    f"{j+1:02}    匹配 {sum(tag=='候选' for _,tag in g)}/{p[0]}    起点 "
                    + ", ".join(f"{x:.1f}" for x in g[0][0].xyz)
                    for j, g in enumerate(groups)
                ]
                text, ok = QInputDialog.getItem(
                    self, "电极候选", "选择一组候选并核对 CT 原图位置", labels, 0, False
                )
                if not ok:
                    return
                group = groups[labels.index(text)]
            self.dialog(group, p[1])

        self.win.submit(
            "搜索 CT 高亮区域及等距触点…", partial(self.g.detect, self.layer, *p, anchors), done
        )
