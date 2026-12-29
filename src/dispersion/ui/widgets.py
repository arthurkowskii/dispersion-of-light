"""Small custom widgets and formatting helpers for the UI."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QWidget

from dispersion.ui import style


def format_duration(seconds: float | None) -> str:
    if seconds is None or seconds <= 0:
        return "—"
    total = int(round(seconds))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def format_elapsed(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.1f} s" if seconds < 10 else f"{seconds:.0f} s"
    minutes, secs = divmod(int(round(seconds)), 60)
    if minutes >= 60:
        hours, minutes = divmod(minutes, 60)
        return f"{hours} h {minutes:02d} min"
    return f"{minutes} min {secs:02d} s"


def format_go(num_bytes: int) -> str:
    return f"{num_bytes / 1_000_000_000:.2f} Go".replace(".", ",")


def paint_prism(painter: QPainter, size: float) -> None:
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0.0, 0.0, size, size), size * 0.24, size * 0.24)
    painter.fillPath(path, QColor(style.SURFACE_2))
    painter.setPen(QPen(QColor(style.BORDER_STRONG), max(1.0, size * 0.03)))
    painter.drawPath(path)
    heights = [0.32, 0.52, 0.74, 0.60, 0.42, 0.26]
    colors = [
        style.SPECTRUM[0],
        style.SPECTRUM[1],
        style.SPECTRUM[2],
        style.SPECTRUM[3],
        style.SPECTRUM[4],
        style.SPECTRUM[6],
    ]
    inner = size * 0.72
    bar_w = inner / (len(heights) * 1.75)
    gap = bar_w * 0.75
    total_w = len(heights) * bar_w + (len(heights) - 1) * gap
    start_x = (size - total_w) / 2
    base_y = size * 0.78
    for index, (height_ratio, color) in enumerate(zip(heights, colors, strict=True)):
        bar_h = inner * height_ratio
        rect = QRectF(start_x + index * (bar_w + gap), base_y - bar_h, bar_w, bar_h)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        painter.drawRoundedRect(rect, bar_w * 0.45, bar_w * 0.45)


def make_app_icon() -> QIcon:
    icon = QIcon()
    for size in (32, 48, 64, 128, 256):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        paint_prism(painter, float(size))
        painter.end()
        icon.addPixmap(pixmap)
    return icon


class PrismMark(QWidget):
    def __init__(self, parent: QWidget | None = None, size: int = 40) -> None:
        super().__init__(parent)
        self._size = size
        self.setFixedSize(size, size)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        painter = QPainter(self)
        paint_prism(painter, float(self._size))
        painter.end()


class SpectrumStrip(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(3)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        painter = QPainter(self)
        gradient = QLinearGradient(QPointF(0, 0), QPointF(self.width(), 0))
        stops = len(style.SPECTRUM) - 1
        for index, color in enumerate(style.SPECTRUM):
            gradient.setColorAt(index / stops, QColor(color))
        painter.fillRect(self.rect(), gradient)
        painter.end()
