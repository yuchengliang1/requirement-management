"""C. Composite registered slices without regridding primary data or interpolating labels."""

from dataclasses import replace
import numpy as np
from PySide6.QtGui import QImage
from .planes import Slices
from .overlay import Overlay, compose


class LayerStack:
    draw_marks = Overlay.draw_marks

    def __init__(self, volume, mask):
        self.labels = Slices(replace(volume, pixels=mask))
        self.layers = []
        self.points = []
        self.opacity = 0.45

    def render(self, canvas, gray):
        source = canvas.slices
        a = np.repeat(gray[:, :, None], 3, axis=2).astype(np.float32)
        for overlay in self.layers:
            other = source.read(canvas.plane, canvas.index, overlay.source.image, overlay.inverse)
            rgb = compose(gray, other, replace(overlay.settings, mode="移动"))
            ratio = (other > -3e38)[:, :, None] * (overlay.settings.alpha / 100.0)
            a = a * (1 - ratio) + rgb * ratio
        if self.opacity:
            mask = source.read(canvas.plane, canvas.index, self.labels.image, nearest=True) > 0
            a[mask] = a[mask] * (1 - self.opacity) + np.array([81, 255, 184]) * self.opacity
            interior = mask.copy()
            interior[1:] &= mask[:-1]
            interior[:-1] &= mask[1:]
            interior[:, 1:] &= mask[:, :-1]
            interior[:, :-1] &= mask[:, 1:]
            a[mask & ~interior] = (144, 255, 215)
        rgb = np.ascontiguousarray(a, dtype=np.uint8)
        h, w = gray.shape
        return QImage(rgb.data, w, h, rgb.strides[0], QImage.Format.Format_RGB888).copy()
