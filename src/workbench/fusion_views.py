"""A5. Inspection layout, driven by a single reference index."""

from dataclasses import replace
from functools import partial
import numpy as np
from PySide6.QtCore import Signal, Qt
from PySide6.QtWidgets import QHBoxLayout, QWidget, QVBoxLayout
from visualization.planes import Slices, PLANES
from visualization.view import Panel
from visualization.overlay import Overlay
from .ui import icon


class Inspection(QWidget):
    changed = Signal(object)
    maximize = Signal(int)

    def __init__(self):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        self.items = []
        self.signature = None
        self.expanded = -1
        self.sources = {}
        for i, p in enumerate(PLANES):
            item = Panel(p)
            item.full.setText("")
            item.full.setIcon(icon("full"))
            item.canvas.picked.connect(self.changed)
            item.canvas.stepped.connect(partial(self.step, i))
            item.slider.valueChanged.connect(partial(self.slide, i))
            item.canvas.maximize.connect(partial(self.expand, i))
            self.items.append(item)
            layout.addWidget(item)

    def expand(self, i):
        self.expanded = i if self.expanded != i else -1
        for j, item in enumerate(self.items):
            item.setVisible(self.expanded in (-1, j))

    def slide(self, i, value):
        p = list(self.idx)
        p[self.items[i].axis] = value
        self.changed.emit(tuple(p))

    def step(self, i, d):
        p = self.items[i]
        p.slider.setValue(p.slider.value() + p.sign * d)

    def setup(self, fixed, moving):
        self.fixed = Slices(fixed) if fixed else None
        self.moving = Slices(moving) if moving else None
        self.signature = None
        self.expand(-1)
        for item in self.items:
            item.canvas.layer = None
            item.canvas.slices = None
            item.canvas.pixels = None
            item.canvas.image = item.canvas.image.__class__()

    def paint(self, kind, view, t, points, custom=None):
        self.idx = view.index
        native = kind == "原图"
        compare = kind == "对照"
        sl = self.moving if native else self.fixed
        if not sl:
            return
        planes = [PLANES[view.plane]] * 3 if compare else PLANES
        sig = (kind, view.plane, view.fixed_levels, view.moving_levels)
        for j, (item, p) in enumerate(zip(self.items, planes)):
            mode = ("参考", "移动", "融合")[j] if compare else view.mode
            if sig != self.signature:
                item.plane = item.canvas.plane = p
                item.slider.setStyleSheet(
                    "QSlider::sub-page:horizontal{background:" + p.color + "}"
                )
                item.bind(sl, view.moving_levels if native else view.fixed_levels)
            name = mode + " · " + p.title if compare else p.title + "   " + p.english
            item.caption.setText(name)
            item.caption.setStyleSheet("color:" + p.color + ";font-weight:600")
            item.canvas.layer = None
            item.show_index(view.index)
            if custom is not None:
                ov = custom
            elif native:
                ov = Overlay(
                    self.moving.volume,
                    np.eye(4),
                    replace(view, mode="参考", moving_levels=view.moving_levels),
                    points,
                )
            else:
                ov = Overlay(self.moving.volume, t, replace(view, mode=mode), points)
            item.canvas.overlay(ov)
            item.highlight(j == view.plane if not compare else j == 2)
        self.signature = sig
