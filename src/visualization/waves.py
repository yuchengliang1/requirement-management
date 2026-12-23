"""C5. Raw-channel display. A drag emits a half-open sample interval."""

from PySide6.QtCore import Qt, Signal, QEvent
import numpy as np
import pyqtgraph as pg


class Traces(pg.PlotWidget):
    marked = Signal(int, int)

    def __init__(self):
        super().__init__(background="#080f18", enableMenu=False)
        self.setMinimumSize(280, 128)
        self.setMouseEnabled(x=False, y=False)
        self.hideButtons()
        self.showGrid(x=True, alpha=0.19)
        self.getAxis("left").setWidth(58)
        for side in ("bottom", "left"):
            axis = self.getAxis(side)
            axis.setTextPen("#9fb6ca")
            axis.setPen("#233348")
            axis.setStyle(tickLength=0)
        self.viewport().installEventFilter(self)
        self.viewport().setCursor(Qt.CursorShape.CrossCursor)
        self.reset()

    def reset(self):
        self.clear()
        self.peak_line = None
        self.anchor = self.bounds = None
        self.shade = None

    def render_data(self, start, end, r, channels, data, scale, active):
        self.reset()
        self.bounds = start, end, r.rate
        self.setRange(
            xRange=(start / r.rate, end / r.rate), yRange=(-0.6, len(channels) - 0.4), padding=0
        )
        x = np.arange(start, end) / r.rate
        ticks = []
        for j, i in enumerate(channels):
            y = len(channels) - j - 1
            name = r.channels[i]
            ticks.append((y, name))
            color = "#ffd17a" if name in active else ("#77dcd3" if j % 2 == 0 else "#8abfea")
            self.plot(
                x,
                y + data[j] / scale,
                pen=pg.mkPen(color, width=1),
                autoDownsample=True,
                downsampleMethod="peak",
            )
        self.getAxis("left").setTicks([ticks])
        self.shade = pg.LinearRegionItem(
            (start / r.rate, start / r.rate),
            movable=False,
            brush=pg.mkBrush(246, 188, 88, 42),
            pen=pg.mkPen("#eab964"),
        )
        self.shade.setVisible(False)
        self.addItem(self.shade, ignoreBounds=True)

    def highlight(self, span):
        if self.shade is not None:
            self.shade.setVisible(span is not None)
            if span:
                self.shade.setRegion(tuple(t / self.bounds[2] for t in span))

    def peak(self, sample):
        if self.peak_line is not None:
            self.removeItem(self.peak_line)
            self.peak_line = None
        if self.bounds and sample is not None and self.bounds[0] <= sample < self.bounds[1]:
            self.peak_line = pg.InfiniteLine(
                pos=sample / self.bounds[2],
                angle=90,
                movable=False,
                pen=pg.mkPen("#7ee5ff", width=1.4, style=Qt.DashLine),
            )
            self.addItem(self.peak_line, ignoreBounds=True)

    def eventFilter(self, obj, event):
        if obj is self.viewport() and getattr(self, "bounds", None):
            kind = event.type()
            if kind in (
                QEvent.Type.MouseButtonPress,
                QEvent.Type.MouseMove,
                QEvent.Type.MouseButtonRelease,
            ):
                view = self.getViewBox()
                pos = self.mapToScene(event.position().toPoint())
                lo, hi, rate = self.bounds
                x = min(hi, max(lo, round(view.mapSceneToView(pos).x() * rate)))
                if (
                    kind == QEvent.Type.MouseButtonPress
                    and event.button() == Qt.MouseButton.LeftButton
                    and view.sceneBoundingRect().contains(pos)
                ):
                    self.anchor = x
                    return True
                if self.anchor is not None:
                    a, b = sorted((self.anchor, x))
                    a = min(a, hi - 1)
                    b = max(b, a + 1)
                    self.highlight((a, b))
                    if kind == QEvent.Type.MouseButtonRelease:
                        self.anchor = None
                        self.marked.emit(a, b)
                    return True
        return super().eventFilter(obj, event)
