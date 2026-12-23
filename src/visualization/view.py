"""Read-only Qt view. User gestures emit intentions to the workbench."""

import numpy as np
from PySide6.QtCore import Qt, QPointF, QRectF, Signal
from PySide6.QtGui import QImage, QPainter, QColor, QPen, QFont
from PySide6.QtWidgets import (
    QWidget,
    QFrame,
    QHBoxLayout,
    QVBoxLayout,
    QLabel,
    QToolButton,
    QSlider,
)


class Canvas(QWidget):
    picked = Signal(object)
    stepped = Signal(int)
    activated = Signal()
    maximize = Signal()

    def __init__(self, plane):
        super().__init__()
        self.plane = plane
        self.slices = self.index = self.plane_value = self.pixels = None
        self.image = QImage()
        self.lines = True
        self.mark = None
        self.layer = None
        self.setMinimumSize(150, 110)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setToolTip("单击或拖动定位 · 滚轮逐层浏览 · 双击放大或还原")

    def set_index(self, index):
        self.index = index
        level = self.slices.geo.world(index)[self.plane.normal]
        if level != self.plane_value:
            self.plane_value = level
            self.pixels = self.slices.read(self.plane, index)
            self.window_level(*self.settings)
        self.update()

    def overlay(self, layer):
        self.layer = layer
        if self.pixels is not None:
            self.window_level(*self.settings)

    def window_level(self, width, center):
        self.settings = width, center
        if self.pixels is None:
            return
        values = np.maximum(self.pixels, center - width / 2)
        gray = np.clip((values - center) * (255.0 / width) + 127.5, 0, 255).astype(np.uint8)
        h, w = gray.shape
        self.image = QImage(
            gray.data, w, h, gray.strides[0], QImage.Format.Format_Grayscale8
        ).copy()
        if self.layer is not None:
            self.image = self.layer.render(self, gray)
        self.update()

    def target(self):
        u, v = self.plane.horizontal, self.plane.vertical
        w, h = (self.slices.size * self.slices.step)[[u, v]]
        scale = min((self.width() - 52) / w, (self.height() - 38) / h)
        rect = QRectF(0, 0, w * scale, h * scale)
        rect.moveCenter(QPointF(self.width() / 2, self.height() / 2))
        return rect

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#05080d"))
        if self.image.isNull():
            p.end()
            return
        r = self.target()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(r, self.image)
        if self.layer is not None:
            self.layer.draw_marks(self, p, r)
        u, v = self.slices.position(self.plane, self.index)
        x = r.left() + (u + 0.5) * r.width() / self.image.width()
        y = r.top() + (v + 0.5) * r.height() / self.image.height()
        if self.lines:
            color = QColor(self.plane.color)
            color.setAlpha(185)
            p.setPen(QPen(color, 1))
            for a, b, c, d in [
                (x, r.top(), x, y - 6),
                (x, y + 6, x, r.bottom()),
                (r.left(), y, x - 6, y),
                (x + 6, y, r.right(), y),
            ]:
                p.drawLine(QPointF(a, b), QPointF(c, d))
        if (
            self.mark is not None
            and abs(self.slices.geo.world(self.mark)[self.plane.normal] - self.plane_value) < 1e-5
        ):
            a, b = self.slices.position(self.plane, self.mark)
            center = QPointF(
                r.left() + (a + 0.5) * r.width() / self.image.width(),
                r.top() + (b + 0.5) * r.height() / self.image.height(),
            )
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(QPen(QColor("#ffc566"), 2))
            p.drawEllipse(center, 8, 8)
            p.drawEllipse(center, 2, 2)
        p.setFont(QFont("Consolas", 10, QFont.Weight.Bold))
        w, h = self.width(), self.height()
        for label, (cx, cy) in zip(
            self.plane.letters, [(15, h / 2), (w - 15, h / 2), (w / 2, 11), (w / 2, h - 11)]
        ):
            box = QRectF(cx - 9, cy - 9, 18, 18)
            p.fillRect(box, QColor(5, 8, 13, 210))
            p.setPen(QColor("#c8d6e6"))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, label)
        p.setFont(QFont("Consolas", 9))
        p.setPen(QColor("#97aabe"))
        p.drawText(12, h - 11, "W %.1f   L %.1f" % self.settings)
        p.end()

    def mousePressEvent(self, event):
        self.activated.emit()
        self.mouseMoveEvent(event)

    def mouseMoveEvent(self, event):
        if not self.slices or not event.buttons() & Qt.MouseButton.LeftButton:
            return
        r = self.target()
        pos = event.position()
        if r.contains(pos):
            i = self.slices.pick(
                self.plane,
                self.index,
                (pos.x() - r.left()) * self.image.width() / r.width() - 0.5,
                (pos.y() - r.top()) * self.image.height() / r.height() - 0.5,
            )
            if i is not None:
                self.picked.emit(i)

    def wheelEvent(self, event):
        if self.slices and event.angleDelta().y():
            self.activated.emit()
            self.stepped.emit(1 if event.angleDelta().y() > 0 else -1)
            event.accept()

    def mouseDoubleClickEvent(self, event):
        self.maximize.emit()


class Panel(QFrame):
    def __init__(self, plane):
        super().__init__()
        self.plane = plane
        self.canvas = Canvas(plane)
        self.setObjectName("plane")
        self.setMinimumWidth(235)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(1, 1, 1, 1)
        layout.setSpacing(0)
        line = QHBoxLayout()
        line.setContentsMargins(11, 3, 5, 3)
        title = QLabel(
            f"{plane.title}   <span style='font-size:10px; color:{plane.color}'>{plane.english}</span>"
        )
        title.setStyleSheet("font-weight:600")
        self.caption = title
        line.addWidget(title)
        line.addStretch()
        self.counter = QLabel()
        self.counter.setStyleSheet("font:12px Consolas;color:#bbc8d8")
        line.addWidget(self.counter)
        self.full = QToolButton()
        self.full.setToolTip("放大或还原当前视图")
        self.full.setText("⛶")
        self.full.setFixedSize(28, 26)
        self.full.setStyleSheet("QToolButton{padding:3px}")
        self.full.clicked.connect(self.canvas.maximize)
        line.addWidget(self.full)
        layout.addLayout(line)
        layout.addWidget(self.canvas, 1)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setStyleSheet(
            "QSlider{margin: 0 10px; height: 19px;} QSlider::sub-page:horizontal{background:"
            + plane.color
            + ";border-radius:1px;}"
        )
        layout.addWidget(self.slider)

    def bind(self, slices, settings):
        c = self.canvas
        c.slices = slices
        c.layer = None
        c.mark = None
        c.image = QImage()
        c.pixels = c.plane_value = None
        c.settings = settings
        self.axis, self.sign = slices.slice_axis(self.plane)
        self.slider.blockSignals(True)
        self.slider.setRange(0, slices.geo.shape[self.axis] - 1)
        self.slider.setInvertedAppearance(self.sign < 0)
        self.slider.blockSignals(False)

    def show_index(self, index):
        value = index[self.axis]
        self.slider.blockSignals(True)
        self.slider.setValue(value)
        self.slider.blockSignals(False)
        self.counter.setText(f"{'IJK'[self.axis]}  {value} / {self.slider.maximum()}")
        self.canvas.set_index(index)

    def highlight(self, active):
        color = self.plane.color if active else "#2a3544"
        self.setStyleSheet(
            "QFrame#plane { background:#151e2a;border:1px solid " + color + ";border-radius:5px; }"
        )
