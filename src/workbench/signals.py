"""A5. A shared selection drives the waveform, evidence and MRI."""

from functools import partial
from pathlib import Path
from uuid import uuid4
from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QSlider,
    QComboBox,
    QListWidget,
    QFileDialog,
    QMessageBox,
    QSizePolicy,
)
from application.review import latest
from visualization.waves import Traces
from platform_core.review import DECISIONS
from .decisions import decide, editor, history
from .brain import compute, FitDialog
from .analysis import SignalLab
from .ui import button, label, row


class Signals(QWidget):
    loaded = Signal(int, object)

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.g = win.projects
        self.serial = 0
        self.current = None
        self.r = None
        self.pending = None
        self.loaded.connect(self.finish, Qt.ConnectionType.QueuedConnection)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 5, 6, 5)
        left = QVBoxLayout()
        right = QVBoxLayout()
        layout.addLayout(left, 1)
        body = QWidget()
        body.setFixedWidth(314)
        body.setLayout(right)
        right.setContentsMargins(7, 0, 2, 0)
        layout.addWidget(body)
        self.info = label("", "font:bold 13px Consolas;color:#80e4d5")
        self.info.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.page, self.duration, self.scale = QComboBox(), QComboBox(), QComboBox()
        for n in (1, 2, 5, 10):
            self.duration.addItem(f"{n} s", n)
        for n in (20, 50, 100, 200, 500, 1000):
            self.scale.addItem(f"{n} µV / 行", n)
        self.duration.setCurrentIndex(2)
        self.scale.setCurrentIndex(2)
        self.duration.currentIndexChanged.connect(self.center)
        self.scale.currentIndexChanged.connect(self.request)
        self.page.currentIndexChanged.connect(self.request)
        self.linked = QComboBox()
        self.linked.setMaximumWidth(230)
        self.linked.activated.connect(self.follow_marker)
        self.linked.hide()
        self.focus_channel = ""
        controls = row(self.info, self.linked, self.page, self.duration, self.scale)
        controls.setStretch(0, 1)
        left.addLayout(controls)
        self.plot = Traces()
        self.plot.marked.connect(self.marked)
        left.addWidget(self.plot, 1)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.valueChanged.connect(self.request)
        self.time = label("", "font:12px Consolas;color:#afc5d9")
        back, forward = button("‹"), button("›")
        for b, sign in ((back, -1), (forward, 1)):
            b.clicked.connect(
                lambda _, s=sign: self.slider.setValue(
                    self.slider.value() + s * self.width_samples()
                )
            )
        left.addLayout(row(back, self.slider, forward, self.time))
        self.range = label("拖动波形划选采样区间", "color:#f5c578;font:13px 'Microsoft YaHei UI'")
        self.range.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.new = button("＋ 标记")
        self.new.clicked.connect(lambda: self.edit(False))
        self.modify = button("修订")
        self.modify.clicked.connect(lambda: self.edit(True))
        self.explore = button("信号分析")
        self.explore.clicked.connect(self.analysis)
        actions = row(self.range, self.explore, self.new, self.modify)
        actions.setStretch(0, 1)
        left.addLayout(actions)
        self.title = label("事件", "font-weight:600;color:#d1e2f2")
        self.load = button("导入", style="link")
        self.load.clicked.connect(self.import_events)
        self.template = button("模板", style="link")
        self.template.clicked.connect(self.write_template)
        self.archive = button("历史", style="link")
        self.archive.clicked.connect(lambda: history(win))
        right.addLayout(row(self.title, None, self.template, self.load, self.archive))
        self.events = QListWidget()
        self.events.setMinimumHeight(70)
        self.events.currentRowChanged.connect(self.select)
        right.addWidget(self.events, 1)
        self.choice = QComboBox()
        self.choice.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.choice.currentIndexChanged.connect(self.locate)
        self.detail = button("拟合详情", style="link")
        self.detail.clicked.connect(self.show_fit)
        self.detail.hide()
        choices = row(self.choice, self.detail)
        choices.setStretch(0, 1)
        right.addLayout(choices)
        self.status = label("", "font-size:12px;color:#8fb4cf")
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.review = button("复核", style="primary")
        self.review.clicked.connect(self.freeze)
        self.source = button("计算脑源")
        self.source.setToolTip("从事件区间的头皮 EEG 计算单偶极子位置。仅供研究。")
        self.source.clicked.connect(lambda: compute(self))
        self.source.setEnabled(False)
        summary = row(self.status, self.source, self.review)
        summary.setStretch(0, 1)
        right.addLayout(summary)
        self.setStyleSheet(
            """
        QListWidget{border:1px solid #2a3849;border-radius:4px;background:#0b121b;outline:none}
        QListWidget::item{padding:7px 4px;border-bottom:1px solid #192738}
        QListWidget::item:selected{background:#174443;color:#a3f5e7}
        QListWidget::item:hover{background:#233449}
        QPushButton{padding:4px 8px}
        """
        )

    def bind(self, session, selected=None):
        self.serial += 1
        if self.pending:
            self.pending.cancel()
            self.pending = None
        self.win.sidebar.show_evidence(None, None)
        self.r = r = session.recording
        self.plot.reset()
        self.current = None
        self.span = None
        self.win.marker(None)
        self.setVisible(r is not None)
        if not r:
            return
        writable = bool(session.project)
        for b in (self.load, self.template, self.new):
            b.setEnabled(writable)
        self.info.setText(f"EEG   {r.rate:g} Hz   /   {len(r.channels)} CH")
        self.info.setToolTip(" · ".join(r.channels))
        with QSignalBlocker(self.page):
            self.page.clear()
            for i in range(0, len(r.channels), 8):
                self.page.addItem(f"通道 {i+1}–{min(i+8,len(r.channels))}", i)
        with QSignalBlocker(self.slider):
            self.slider.setValue(0)
        self.populate(selected or (session.events[0] if not writable else None))

    def populate(self, selected):
        s = self.win.session
        self.archive.setEnabled(bool(s.snapshots))
        self.archive.setText(f"历史 {len(s.snapshots)}")
        self.title.setText(f"事件   {len(s.events):02}")
        with QSignalBlocker(self.events):
            self.events.clear()
            for e in s.events:
                n = latest(s.snapshots, e.rev)
                state = (
                    DECISIONS[s.snapshots[n - 1].decision]
                    if n
                    else (
                        f"{len(e.direct)} 候选"
                        if len(e.direct) > 1
                        else "已关联" if e.direct else "组级" if e.groups else "待审"
                    )
                )
                self.events.addItem(
                    f"{e.key[:8]}    {e.start/self.r.rate:.3f} s     {e.label[:7]}    ·    {state}"
                )
                self.events.item(self.events.count() - 1).setToolTip(
                    f"{e.rev}   {e.label}   {', '.join(e.channels) or '全通道'}"
                )
            self.events.setCurrentRow(s.events.index(selected) if selected else -1)
        self.select(self.events.currentRow())

    def select(self, i):
        self.focus_channel = ""
        self.linked.setCurrentIndex(0)
        self.win.marker(None)
        self.current = e = self.win.session.events[i] if i >= 0 else None
        self.span = (e.start, e.end) if e else None
        self.modify.setEnabled(bool(e and self.win.session.project))
        self.review.setEnabled(bool(e and self.win.session.project))
        with QSignalBlocker(self.choice):
            self.choice.clear()
            if e and e.direct:
                if len(e.direct) > 1:
                    self.choice.addItem("选择一个定位结果…", "")
                for p in e.direct:
                    text = (
                        f"{p.result}  ·  {p.method}"
                        if p.fit
                        else f"{p.result}    /    {p.method}    ·    {p.frame}"
                    )
                    self.choice.addItem(text, p.link)
            else:
                self.choice.addItem("无单事件定位" if e else "选择事件查看定位", "")
            self.choice.setEnabled(bool(e and len(e.direct) > 1))
        if e and e.channels:
            with QSignalBlocker(self.page):
                self.page.setCurrentIndex(self.r.channels.index(e.channels[0]) // 8)
        self.locate()
        self.center()

    def locate(self):
        self.win.marker(None)
        e = self.current
        self.source.setEnabled(bool(e))
        self.detail.hide()
        self.sel = None
        self.status.setToolTip("")
        self.choice.setToolTip("")
        if e:
            self.sel = sel = self.g.selection(
                e, self.win.session.volume, self.choice.currentData() or ""
            )
            self.win.marker(sel.index)
            if sel.point and sel.point.fit:
                self.detail.show()
            self.status.setText(sel.message)
            detail = "\n".join(
                f"{p.group or '直接'}  {p.result}  {p.xyz} mm  {p.frame}  {p.source}"
                for p in e.direct + e.groups
            )
            self.status.setToolTip(detail)
            self.choice.setToolTip(detail)
        else:
            self.status.setText("未选中事件")
        self.win.sidebar.show_evidence(e, self.sel)
        self.update_peak()

    def update_peak(self):
        p = self.sel.point if self.current and self.sel else None
        self.plot.peak(p.fit.peak if p and p.fit else None)

    def show_fit(self):
        if self.current and self.sel and self.sel.point and self.sel.point.fit:
            FitDialog(self.win, self.win.session, self.current, self.sel.point, stored=True).exec()

    def width_samples(self):
        return min(self.r.count, max(1, round(self.duration.currentData() * self.r.rate)))

    def center(self):
        if not self.r:
            return
        n = self.width_samples()
        mid = sum(self.span) // 2 if self.span else self.slider.value() + n // 2
        with QSignalBlocker(self.slider):
            self.slider.setRange(0, self.r.count - n)
            self.slider.setPageStep(n)
            self.slider.setValue(mid - n // 2 if self.current or self.span else 0)
        self.request()

    def request(self):
        if not self.r:
            return
        self.serial += 1
        if self.pending:
            self.pending.cancel()
        self.plot.reset()
        r = self.r
        start = self.slider.value()
        end = start + self.width_samples()
        i = self.page.currentData()
        channels = tuple(range(i, min(i + 8, len(r.channels))))
        self.time.setText(f"{start/r.rate:.2f} – {end/r.rate:.2f} / {r.count/r.rate:g} s")
        self.params = (start, end, r, channels)
        seq = self.serial
        self.pending = self.win.pool.submit(self.g.read_window, r, start, end, channels)
        self.explore.setEnabled(False)
        self.pending.add_done_callback(lambda f: self.loaded.emit(seq, f))
        self.describe()

    def finish(self, seq, future):
        if seq != self.serial or not self.r:
            return
        self.pending = None
        try:
            data = future.result()
        except Exception:
            self.range.setText("信号读取失败，请检查项目文件后重开")
            return
        self.plot.render_data(
            *self.params,
            data,
            self.scale.currentData(),
            (
                self.current.channels
                if self.current
                else ((self.focus_channel,) if self.focus_channel else ())
            ),
        )
        self.plot.highlight(self.span)
        self.explore.setEnabled(True)
        self.update_peak()

    def marked(self, a, b):
        self.focus_channel = ""
        self.linked.setCurrentIndex(0)
        with QSignalBlocker(self.events):
            self.events.setCurrentRow(-1)
        self.current = None
        self.span = (a, b)
        self.review.setEnabled(False)
        self.modify.setEnabled(False)
        with QSignalBlocker(self.choice):
            self.choice.clear()
            self.choice.addItem("新划选区间")
            self.choice.setEnabled(False)
        self.locate()
        self.describe()
        self.request()

    def set_links(self, series, points):
        self.linked.clear()
        self.linked.addItem("通道与标记…", None)
        previous = self.focus_channel
        self.focus_channel = ""
        if series and self.r:
            positions = dict(points)
            for p in self.win.session.fusion.markers:
                if p.series == series.key and p.channel and p.name in positions:
                    self.linked.addItem(
                        f"{p.channel}    /    {p.name}", (p.channel, tuple(positions[p.name]))
                    )
        self.linked.setVisible(self.linked.count() > 1)
        if previous and self.r:
            self.request()

    def follow_marker(self, i):
        data = self.linked.itemData(i)
        if not data:
            self.focus_channel = ""
            self.request()
            return
        channel, xyz = data
        index = self.win.slices.geo.index(xyz)
        if index is None:
            return
        with QSignalBlocker(self.events):
            self.events.setCurrentRow(-1)
        self.current = self.span = None
        self.review.setEnabled(False)
        self.modify.setEnabled(False)
        with QSignalBlocker(self.choice):
            self.choice.clear()
            self.choice.addItem("通道关联 · 非事件定位")
            self.choice.setEnabled(False)
        self.locate()
        self.focus_channel = channel
        with QSignalBlocker(self.page):
            self.page.setCurrentIndex(self.r.channels.index(channel) // 8)
        self.win.move_to(index)
        self.request()

    def describe(self):
        if self.span:
            a, b = self.span
            name = self.current.rev if self.current else "划选"
            outside = "窗口外   " if b <= self.params[0] or a >= self.params[1] else ""
            self.range.setText(
                f"{outside}{name}    [{a}, {b})    ·    {b-a} 点    ·    {(b-a)*1000/self.r.rate:g} ms"
            )
        else:
            self.range.setText("拖动波形划选区间，或点击标记输入采样点")

    def analysis(self):
        if self.r and not self.pending:
            dlg = SignalLab(self)
            dlg.exec()
            dlg.deleteLater()

    def edit(self, modify):
        prior = self.current if modify else None
        args = editor(self, self.r, self.span or self.params[:2], prior)
        if args:
            self.win.submit(
                "保存事件修订…", partial(self.g.edit, self.win.session, prior, *args), self.updated
            )

    def updated(self, result):
        self.win.session, e = result
        self.populate(e)

    def freeze(self):
        args = decide(self, self.current, self.sel)
        if args:
            session = self.win.session
            previous = latest(session.snapshots, self.current.rev)
            self.win.submit(
                "正在冻结快照…",
                partial(self.g.review, session, self.current, *args, previous, uuid4().hex),
                self.frozen,
            )

    def frozen(self, result):
        session, snap = result
        self.updated((session, snap.event))
        if snap.chosen:
            self.choice.setCurrentIndex(self.choice.findData(snap.chosen))
        self.win.statusBar().showMessage(f"已保存只读快照 S{snap.number:04}，可从历史导出", 6000)

    def write_template(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "仅用于本地事件导入，含研究代号与文件摘要", "input-template.json", "JSON (*.json)"
        )
        if path:
            self.win.submit(
                "生成模板…",
                partial(self.g.write_template, self.win.session, Path(path)),
                lambda _: self.win.statusBar().showMessage("已保存本地事件模板", 5000),
            )

    def import_events(self):
        path, _ = QFileDialog.getOpenFileName(self, "导入 M1 事件与外部定位", "", "JSON (*.json)")
        if (
            path
            and QMessageBox.question(
                self,
                "核对事件来源",
                "请确认事件包来自当前项目和检查。通过完整性校验后将追加到项目。",
            )
            == QMessageBox.StandardButton.Yes
        ):
            self.win.submit(
                "核对事件包与项目资产…",
                partial(self.g.import_events, self.win.session, Path(path)),
                self.updated,
            )
