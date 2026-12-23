"""C. Sensor measurements and their fitted values on a common symmetric scale."""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPolygonF, QPen
from PySide6.QtWidgets import QWidget


class FitChart(QWidget):
    def __init__(self, fit):
        super().__init__()
        self.fit = fit
        self.setMinimumSize(max(620, len(fit.channels) * 48), 150)

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#0a121d"))
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        f = self.fit
        h = self.height() - 46
        mid = 12 + h / 2
        scale = max(0.000001, *map(abs, f.observed + f.predicted)) * 1.12
        left = 65
        step = (self.width() - left - 10) / len(f.channels)
        for tick in (-1, -0.5, 0, 0.5, 1):
            y = mid - tick * h / 2
            p.setPen(QColor("#3a546b" if not tick else "#203346"))
            p.drawLine(QPointF(left, y), QPointF(self.width() - 10, y))
            p.setPen(QColor("#92a9c1"))
            p.drawText(
                QRectF(2, y - 10, left - 10, 20),
                Qt.AlignRight | Qt.AlignVCenter,
                f"{tick*scale:.1f}",
            )
        for i, (name, actual, predicted) in enumerate(zip(f.channels, f.observed, f.predicted)):
            x = left + step * (i + 0.5)
            a = mid - actual * h / (2 * scale)
            b = mid - predicted * h / (2 * scale)
            p.setPen(QPen(QColor("#67849c"), 1.2))
            p.drawLine(QPointF(x - 5, a), QPointF(x + 5, b))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#55dac8"))
            p.drawEllipse(QPointF(x - 5, a), 4, 4)
            p.setBrush(QColor("#ffbd6c"))
            p.drawPolygon(
                QPolygonF(
                    [QPointF(x + 5 + dx, b + dy) for dx, dy in [(0, -5), (5, 0), (0, 5), (-5, 0)]]
                )
            )
            p.setPen(QColor("#c6d9ed"))
            title = p.fontMetrics().elidedText(name, Qt.ElideRight, int(step) - 2)
            p.drawText(QRectF(x - step / 2, self.height() - 27, step, 22), Qt.AlignCenter, title)
        p.end()
