"""A. Explore the visible window or review explicitly selected epochs, without modifying EEG."""

from functools import partial
from pathlib import Path
import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QComboBox,
    QFileDialog,
    QWidget,
    QSizePolicy,
)
from platform_core.electrodes import Settings
from platform_core.models import Problem
from visualization.analysis import Analysis
from .ui import row, label, button
from .shaft_dialog import number, TEAL, NOTE


class SignalLab(QDialog):
    ready = Signal(int, object)

    def __init__(self, panel):
        super().__init__(panel.win)
        self.panel = panel
        self.win = panel.win
        self.g = panel.g
        self.s = self.win.session
        self.r = self.s.recording
        self.start, self.end = panel.params[:2]
        self.seq = 0
        self.result = None
        self.task = None
        self.ready.connect(self.loaded, Qt.QueuedConnection)
        self.setWindowTitle("信号分析  /  研究预览")
        self.resize(1120, 690)
        root = QHBoxLayout(self)
        left = QWidget()
        left.setFixedWidth(223)
        controls = QVBoxLayout(left)
        controls.setContentsMargins(2, 4, 5, 3)
        root.addWidget(left)
        main = QVBoxLayout()
        root.addLayout(main, 1)
        self.channels = QListWidget()
        self.events = QListWidget()

        def checklist(title, widget):
            yes = button("全选", style="link")
            no = button("清空", style="link")
            yes.clicked.connect(lambda: self.toggle(widget, True))
            no.clicked.connect(lambda: self.toggle(widget, False))
            controls.addLayout(row(label(title, TEAL), None, yes, no))
            controls.addWidget(widget, 1)

        checklist("分析通道", self.channels)
        checklist("叠加事件", self.events)
        self.setStyleSheet(
            "QListWidget{background:#091522;border:1px solid #2e4052;border-radius:4px} QListWidget::item{padding:4px;color:#d0deee} QListWidget::item:selected{background:#244255} QPushButton{padding:6px 10px}"
        )
        for ch in self.r.channels:
            item = QListWidgetItem(ch, self.channels)
            item.setCheckState(Qt.Checked)
        for e in self.s.events:
            item = QListWidgetItem(f"{e.key}   {e.start/self.r.rate:.3f}s   {e.label}", self.events)
            item.setCheckState(Qt.Checked if e == panel.current else Qt.Unchecked)
            item.setToolTip(e.rev + "  " + e.label)
        self.target = QComboBox()
        self.target.addItems(list(self.r.channels))
        self.target.setCurrentIndex(
            self.r.channels.index(panel.current.channels[0])
            if panel.current and panel.current.channels
            else panel.page.currentData()
        )
        self.mode = QComboBox()
        self.mode.addItems(["波形", "功率谱", "时频图", "事件叠加与平均"])
        self.mode.setCurrentIndex(1)
        self.ref = QComboBox()
        self.ref.addItems(["原始参考", "勾选通道平均"])
        self.hp = number(0, 1000, 0, 1)
        self.lp = number(0, 4000, 0, 1)
        self.notch = QComboBox()
        self.notch.addItems(["关闭", "50 Hz", "60 Hz"])
        self.scale = QComboBox()
        self.scale.addItems(["50 µV", "100 µV", "200 µV", "500 µV"])
        self.scale.setCurrentIndex(1)
        self.go = button("更新分析", style="primary")
        self.go.clicked.connect(self.compute)
        self.save = button("导出数据")
        self.save.clicked.connect(self.export)
        self.save.setEnabled(False)
        close = button("关闭")
        close.clicked.connect(self.reject)
        bounds = f"{self.start/self.r.rate:.3f} – {self.end/self.r.rate:.3f} s"
        main.addLayout(
            row(
                label("信号分析", TEAL),
                label(f"{bounds}    /    {self.r.rate:g} Hz", NOTE),
                None,
                self.save,
                close,
            )
        )
        main.addLayout(row(label("目标"), self.target, self.mode, self.ref, self.scale))
        main.addLayout(
            row(
                label("高通 Hz"),
                self.hp,
                label("低通 Hz"),
                self.lp,
                label("陷波"),
                self.notch,
                self.go,
            )
        )
        self.plot = Analysis()
        main.addWidget(self.plot, 1)
        self.info = label("", TEAL)
        self.info.setWordWrap(True)
        main.addWidget(self.info)
        tip = label(
            "0 表示关闭。事件叠加按起点对齐，蓝线为逐次波形，金线为等权平均。改动只用于本窗口，不会更新既有脑源结果或电极设置。",
            NOTE,
        )
        tip.setWordWrap(True)
        main.addWidget(tip)
        for w in [self.mode, self.target, self.ref, self.notch, self.scale]:
            w.activated.connect(self.compute)
        for w in [self.hp, self.lp]:
            w.valueChanged.connect(self.invalidate)
        self.channels.itemChanged.connect(self.invalidate)
        self.events.itemChanged.connect(self.invalidate)
        self.channels.itemClicked.connect(self.choose_channel)
        self.compute()

    def choose_channel(self, item):
        if item.checkState() == Qt.Checked:
            self.target.setCurrentIndex(self.channels.row(item))
            self.compute()

    def toggle(self, w, on):
        w.blockSignals(True)
        for k in range(w.count()):
            w.item(k).setCheckState(Qt.Checked if on else Qt.Unchecked)
        w.blockSignals(False)
        self.invalidate()

    def invalidate(self, *args):
        self.seq += 1
        if self.task:
            self.task.cancel()
        self.result = None
        self.plot.clear_data()
        self.save.setEnabled(False)
        self.info.setText("选择已变化，点击「更新分析」。")

    def compute(self, *args):
        self.invalidate()
        self.plot.setCurrentIndex(self.mode.currentIndex())
        indices = tuple(
            i
            for i in range(self.channels.count())
            if self.channels.item(i).checkState() == Qt.Checked
        )
        target = self.target.currentIndex()
        if target not in indices:
            self.info.setText("请在左侧勾选目标通道，或选择一个已勾选通道。")
            return
        settings = Settings(
            ("raw", "average")[self.ref.currentIndex()],
            self.hp.value(),
            self.lp.value(),
            (0, 50, 60)[self.notch.currentIndex()],
        )
        revs = ()
        if self.mode.currentIndex() == 3:
            revs = tuple(
                e.rev
                for i, e in enumerate(self.s.events)
                if self.events.item(i).checkState() == Qt.Checked
            )
            job = partial(self.g.compare_epochs, self.s, indices, settings, target, revs)
        else:
            job = partial(self.g.inspect_window, self.s, indices, settings, self.start, self.end)
        self.args = (self.s, indices, settings, self.start, self.end, target, revs)
        self.info.setText("正在计算…")
        seq = self.seq
        self.task = self.win.pool.submit(job)
        self.task.add_done_callback(lambda f: self.ready.emit(seq, f) if self.seq == seq else None)

    def loaded(self, seq, future):
        if seq != self.seq:
            return
        self.task = None
        try:
            self.result = future.result()
        except Exception as exc:
            self.info.setText(str(exc) if isinstance(exc, Problem) else "信号分析失败。")
            return
        if self.mode.currentIndex() == 3:
            ms, rows, used, skipped = self.result
            self.plot.draw_epochs(ms, rows)
            self.info.setText(
                f"纳入 {len(used)} 条   ·   平均波形峰峰值 {np.ptp(rows.mean(axis=0)):.2f} µV   ·   基线 −200 至 0 ms   ·   跳过 {len(skipped)} 条"
            )
            self.info.setToolTip("窗口不完整   " + ", ".join(skipped) if skipped else "")
        else:
            t = self.result
            j = self.args[1].index(self.target.currentIndex())
            data = self.g.frequency(t.values[j], t.rate)
            self.plot.draw(
                t, j, self.panel.span, (50, 100, 200, 500)[self.scale.currentIndex()], data
            )
            self.info.setText(
                f"{t.names[j]}    /    峰峰值 {np.ptp(t.values[j]):.2f} µV    /    频谱峰值 {data[0][data[1].argmax()]:.2f} Hz    /    纳入 {len(t.names)} 导"
            )
        self.save.setEnabled(bool(self.s.project))

    def export(self):
        name, _ = QFileDialog.getSaveFileName(
            self, "保存研究结果，平均波形按受控数据保管", "analysis.json", "JSON (*.json)"
        )
        if name:
            self.accept()
            self.win.submit(
                "校验并导出分析数据…",
                partial(self.g.save_analysis, *self.args, Path(name)),
                lambda _: self.win.statusBar().showMessage("已导出信号分析数据。", 5000),
            )

    def done(self, result):
        self.seq += 1
        if self.task:
            self.task.cancel()
        super().done(result)
