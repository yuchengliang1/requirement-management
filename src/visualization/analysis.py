"""C. Bounded trace, spectrum and spectrogram views of the exact selected derivation."""

import numpy as np
from types import SimpleNamespace
from PySide6.QtWidgets import QStackedWidget
from PySide6.QtCore import QRectF
import pyqtgraph as pg
from .waves import Traces


class Analysis(QStackedWidget):
    def __init__(self):
        super().__init__()
        self.waves = Traces()
        self.addWidget(self.waves)
        self.freq = pg.PlotWidget(background="#080f18", enableMenu=False)
        self.tf = pg.PlotWidget(background="#080f18", enableMenu=False)
        self.epochs = pg.PlotWidget(background="#080f18", enableMenu=False)
        self.epochs.setLabel("left", "电位  µV")
        self.epochs.setLabel("bottom", "相对事件起点   ms")
        for w in (self.freq, self.tf, self.epochs):
            w.hideButtons()
            w.setMouseEnabled(x=False, y=False)
            w.showGrid(x=True, y=True, alpha=0.14)
            self.addWidget(w)
        self.freq.setLabel("left", "功率谱密度   dB re 1 µV²/Hz")
        self.freq.setLabel("bottom", "频率   Hz")
        self.tf.setLabel("left", "频率   Hz")
        self.tf.setLabel("bottom", "时间   s   ·   暗 → 亮表示窗内相对能量增强")

    def clear_data(self):
        self.waves.reset()
        self.freq.clear()
        self.tf.clear()
        self.epochs.clear()

    def draw_epochs(self, ms, rows):
        self.clear_data()
        for y in rows:
            self.epochs.plot(ms, y, pen=pg.mkPen((98, 184, 228, 135), width=1))
        self.epochs.addItem(
            pg.InfiniteLine(pos=0, angle=90, movable=False, pen=pg.mkPen("#5cdacc"))
        )
        self.epochs.plot(ms, rows.mean(axis=0), pen=pg.mkPen("#ffc56e", width=2))
        self.epochs.enableAutoRange()

    def draw(self, t, selected, span, scale, spectrum):
        self.clear_data()
        n = len(t.names)
        i = max(0, min(n - 8, selected - 3))
        shown = tuple(range(i, min(n, i + 8)))
        self.waves.render_data(
            t.start,
            t.end,
            SimpleNamespace(rate=t.rate, channels=t.names),
            shown,
            t.values[list(shown)],
            scale,
            (t.names[selected],),
        )
        self.waves.highlight(span)
        if not spectrum:
            return
        f, power, freq, energy, size, step = spectrum
        upper = min(180, t.rate / 2)
        if self.currentIndex() == 1:
            keep = f <= upper
            db = 10 * np.log10(np.maximum(power[keep], 1e-14))
            self.freq.plot(f[keep], db, pen=pg.mkPen("#60d8cf", width=1.6))
            self.freq.setRange(
                xRange=(0, upper), yRange=(max(-140, db.max() - 85), db.max() + 4), padding=0.01
            )
        else:
            keep = freq <= upper
            data = energy[:, keep].T
            image = pg.ImageItem(axisOrder="row-major")
            image.setImage(data, levels=(float(data.max() - 55), float(data.max())))
            colors = np.array(
                [
                    [8, 16, 34],
                    [27, 60, 113],
                    [13, 150, 151],
                    [116, 222, 176],
                    [255, 218, 112],
                    [255, 132, 82],
                ],
                dtype=np.ubyte,
            )
            image.setLookupTable(
                pg.ColorMap(np.linspace(0, 1, len(colors)), colors).getLookupTable(nPts=256)
            )
            dx = step / t.rate
            dy = t.rate / size
            left = (t.start + (size - 1) / 2) / t.rate - dx / 2
            image.setRect(QRectF(left, -dy / 2, dx * data.shape[1], dy * data.shape[0]))
            self.tf.addItem(image)
            self.tf.setRange(xRange=(left, left + dx * data.shape[1]), yRange=(0, upper), padding=0)
