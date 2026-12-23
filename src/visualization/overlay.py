"""C3. Pull original intensities into a reference slice once, mask invalid samples."""

import numpy as np
from PySide6.QtGui import QImage, QColor, QPen, QFont
from PySide6.QtCore import QPointF, QRectF, Qt
from .planes import Slices


def gray(values, levels):
    width, center = levels
    return np.clip(
        (np.maximum(values, center - width / 2) - center) * (255 / width) + 127.5, 0, 255
    ).astype(np.uint8)


def compose(ref, other, display):
    mask = other > -3.0e38
    x = gray(np.where(mask, other, 0), display.moving_levels).astype(np.float32)
    if display.palette == "琥珀":
        fg = np.stack((np.minimum(255, x * 1.5), x * 0.84, np.maximum(0, x * 1.4 - 162)), axis=2)
    elif display.palette == "青绿":
        fg = np.stack((x * 0.28, x, x * 0.87), axis=2)
    else:
        fg = np.repeat(x[:, :, None], 3, axis=2)
    alpha = display.alpha / 100
    if display.mode == "棋盘格":
        y, u = np.indices(mask.shape)
        alpha = (u // max(1, mask.shape[1] // 8) + y // max(1, mask.shape[0] // 8)) % 2
    if display.mode == "参考":
        alpha = 0
    if display.mode == "移动":
        return np.where(mask[:, :, None], fg, 0).astype(np.uint8)
    weight = (mask * alpha)[:, :, None]
    return (ref[:, :, None] * (1 - weight) + fg * weight).astype(np.uint8)


class Overlay:
    def __init__(self, moving, t, settings, points=()):
        self.source = None if settings.mode == "参考" else Slices(moving)
        self.inverse = moving.geometry.inverse @ np.linalg.inv(t)
        self.settings = settings
        self.points = points

    def render(self, canvas, background):
        if self.source is None:
            return canvas.image
        other = canvas.slices.read(canvas.plane, canvas.index, self.source.image, self.inverse)
        rgb = np.ascontiguousarray(compose(background, other, self.settings))
        h, w = other.shape
        return QImage(rgb.data, w, h, rgb.strides[0], QImage.Format.Format_RGB888).copy()

    def draw_marks(self, c, p, r):
        labels = []
        for name, world in self.points:
            normal = c.plane.normal
            if abs(world[normal] - c.plane_value) > c.slices.step[normal] * 0.52:
                continue
            g = c.slices.geo
            pos = g.inverse[:3, :3] @ world + g.inverse[:3, 3]
            u, v = c.slices.position(c.plane, pos)
            pt = QPointF(
                r.left() + (u + 0.5) * r.width() / c.image.width(),
                r.top() + (v + 0.5) * r.height() / c.image.height(),
            )
            labels.append((name, pt))
        paint_labels(p, labels, c.width(), c.height())


def paint_labels(p, labels, width, height):
    """Keep dense adjacent point labels separate and connect each label to its true position."""
    p.save()
    p.setFont(QFont("Consolas", 9, QFont.Weight.Bold))
    boxes = []
    for name, pt in labels:
        active = name.startswith("•")
        pink = QColor("#65fbe0" if active else "#ff9ad4")
        if not 0 <= pt.x() < width or not 0 <= pt.y() < height:
            continue
        p.setPen(QPen(QColor("#4b1934"), 3))
        p.drawEllipse(pt, 4, 4)
        p.setPen(QPen(pink, 1.6))
        p.drawEllipse(pt, 4, 4)
        caption = name[:12]
        w = p.fontMetrics().horizontalAdvance(caption) + 10
        x = max(9, min(width - w - 9, pt.x() - w / 2))
        for off in (-30, 30, -54, 54, -78, 78):
            box = QRectF(x, pt.y() + off - 9, w, 18)
            if not (box.top() > 13 and box.bottom() < height - 20):
                continue
            if any(box.adjusted(-2, -2, 2, 2).intersects(other) for other in boxes):
                continue
            if any(box.adjusted(-5, -5, 5, 5).contains(q) for _, q in labels):
                continue
            boxes.append(box)
            p.setPen(QPen(pink, 1))
            p.drawLine(pt + QPointF(0, 5 if off > 0 else -5), box.center())
            p.fillRect(box, QColor("#093b3c" if active else "#321d32"))
            p.setPen(QColor("#95ffea" if active else "#ffbde3"))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, caption)
            break
    p.restore()
