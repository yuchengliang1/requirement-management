from PySide6.QtCore import Qt, Signal, QTimer, QSignalBlocker
from PySide6.QtWidgets import QVBoxLayout, QWidget, QSlider
from visualization.surface import Projection, surface
from .ui import button, label, row


class Spatial(QWidget):
    ready = Signal(int, object)

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.volume = None
        self.seq = 0
        self.pending = None
        self.view = Projection()
        self.overlay = None
        self.mip = QWidget()
        self.mip_cut = QSlider(Qt.Orientation.Horizontal)
        self.mip_cut.setRange(0, 1000)
        self.mip_cut.setValue(720)
        self.mip_cut.valueChanged.connect(self.schedule)
        self.mip_label = label("")
        self.mip.setLayout(
            row(label("移动影像 · 最大强度投影", "color:#ffc16c"), self.mip_cut, self.mip_label)
        )
        self.mip.hide()
        self.view.rotated.connect(self.rotate)
        self.view.picked.connect(self.pick)
        self.ready.connect(self.finish, Qt.ConnectionType.QueuedConnection)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.draw)
        self.level = QSlider(Qt.Orientation.Horizontal)
        self.level.setRange(0, 1000)
        self.level.valueChanged.connect(self.schedule)
        self.info = label("")
        self.reset = button("初始视角")
        self.reset.clicked.connect(self.home)
        layout = QVBoxLayout(self)
        layout.addLayout(row(label("显示阈值"), self.level, self.info, self.reset))
        layout.addWidget(self.mip)
        layout.addWidget(self.view, 1)
        layout.addLayout(
            row(
                label("拖动旋转  ·  滚轮缩放  ·  双击表面定位切片"),
                None,
                label("十字与金色圈为投影，可能位于表面下方", "color:#f4c677"),
            )
        )
        layout.addWidget(label("灰度阈值预览  ·  未进行组织分割", "color:#90a7be"))

    def set_overlay(self, ov, series):
        self.overlay = (ov, series) if ov else None
        self.mip.setVisible(bool(ov))
        self.view.bind(None)
        self.schedule()

    def bind(self, volume):
        self.volume = volume
        self.seq += 1
        self.timer.stop()
        self.view.bind(None)
        self.view.cursor = self.view.marker = None
        with QSignalBlocker(self.level):
            self.level.setValue(590 if volume and volume.synthetic else 450)
        self.home()

    def home(self):
        self.yaw, self.pitch = 32.0, 24.0
        self.view.zoom = 1.55 if self.volume and self.volume.synthetic else 1.0
        self.schedule()

    def rotate(self, dx, dy):
        self.yaw += dx
        self.pitch = min(89, max(-89, self.pitch + dy))
        self.schedule()

    def pick(self, world):
        if self.volume:
            i = self.volume.geometry.index(world)
            if i is not None:
                self.win.move_to(i)

    def showEvent(self, event):
        if self.volume and self.view.buffer is None:
            self.schedule()

    def schedule(self):
        self.seq += 1
        if self.volume:
            lo, hi = self.volume.limits
            self.value = lo + (hi - lo) * self.level.value() / 1000
            self.info.setText(f"{self.value:.1f}   ·   正在更新")
            if self.isVisible():
                self.timer.start(65)

    def draw(self):
        seq = self.seq
        if self.pending:
            self.pending.cancel()
        layer = None
        if self.overlay:
            ov, s = self.overlay
            lo, hi = s.volume.limits
            hi = max(hi, float(s.volume.pixels.max()))
            cut = lo + (hi - lo) * self.mip_cut.value() / 1000
            self.mip_label.setText(
                f"{s.name}   {cut:.1f} {s.unit or '灰度'}   ·   双击仅定位 MRI 表面"
            )
            layer = (s.volume, ov.inverse, cut, ov.settings.alpha / 100)
        self.pending = self.win.pool.submit(
            surface, self.volume, self.yaw, self.pitch, self.value, layer=layer
        )
        self.pending.add_done_callback(lambda f: self.ready.emit(seq, f))

    def finish(self, seq, future):
        if seq != self.seq:
            return
        self.pending = None
        try:
            self.view.bind(future.result())
            self.info.setText(
                f"{self.value:.1f}   ·   方位 {self.yaw%360:.0f}°   俯仰 {self.pitch:.0f}°"
            )
        except Exception:
            self.view.bind(None)
            self.info.setText("表面预览失败")
