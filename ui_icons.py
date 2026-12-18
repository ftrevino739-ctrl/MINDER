"""Paint MINDER icons locally. No emoji, no downloaded art."""
from __future__ import annotations

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap

from core.icon_shapes import SHAPES, STROKE, VIEW


def _draw(painter: QPainter, name: str, size: int, color: str) -> None:
    ops = SHAPES.get(name) or SHAPES["chat"]
    scale = size / VIEW
    pen = QPen(QColor(color))
    pen.setWidthF(max(1.35, STROKE * scale))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for op in ops:
        kind = op[0]
        if kind == "line":
            _, x1, y1, x2, y2 = op
            painter.drawLine(int(x1 * scale), int(y1 * scale), int(x2 * scale), int(y2 * scale))
        elif kind == "polyline":
            points = op[1]
            for start, end in zip(points, points[1:]):
                painter.drawLine(
                    int(start[0] * scale), int(start[1] * scale),
                    int(end[0] * scale), int(end[1] * scale),
                )
        elif kind == "ellipse":
            _, x, y, w, h = op
            painter.drawEllipse(QRectF(x * scale, y * scale, w * scale, h * scale))


def icon_pixmap(name: str, size: int = 18, color: str = "#d5deea") -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    _draw(painter, name, size, color)
    painter.end()
    return pixmap


def qicon(name: str, color: str = "#d5deea", size: int = 18) -> QIcon:
    return QIcon(icon_pixmap(name, size, color))
