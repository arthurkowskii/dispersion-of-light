"""Custom widgets, logo and formatting helpers for the UI."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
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


# Logo : prisme triangulaire traversé par un faisceau qui se disperse en six
# bandes plates (clin d'œil à Dark Side of the Moon, dessin original).
_PRISM_APEX = QPointF(50.0, 13.0)
_PRISM_LEFT = QPointF(25.0, 79.0)
_PRISM_RIGHT = QPointF(75.0, 79.0)
_BEAM_Y = 50.0
_ENTRY = QPointF(36.1, _BEAM_Y)
_EXIT = QPointF(67.0, 58.0)
_FAN_X = 96.0
_FAN_TOP = 27.0
_FAN_BOTTOM = 93.0
_FAN_GAP = 2.0


def _draw_prism_mark(painter: QPainter, rect: QRectF) -> None:
    """Draw the prism logo in a 100x100 coordinate space mapped onto ``rect``."""
    side = min(rect.width(), rect.height())
    if side <= 0:
        return
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.translate(
        rect.x() + (rect.width() - side) / 2.0, rect.y() + (rect.height() - side) / 2.0
    )
    painter.scale(side / 100.0, side / 100.0)

    # Faisceau entrant (blanc cassé).
    beam = QPolygonF(
        [
            QPointF(4.0, _BEAM_Y - 3.4),
            QPointF(_ENTRY.x() + 0.6, _BEAM_Y - 3.4),
            QPointF(_ENTRY.x() + 0.6, _BEAM_Y + 3.4),
            QPointF(4.0, _BEAM_Y + 3.4),
        ]
    )
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(style.TEXT))
    painter.drawPolygon(beam)

    # Trajet interne, discret, jusqu'à la face de sortie.
    inside_pen = QPen(QColor(237, 236, 230, 150), 2.4)
    inside_pen.setCapStyle(Qt.PenCapStyle.FlatCap)
    painter.setPen(inside_pen)
    painter.drawLine(_ENTRY, _EXIT)

    # Éventail dispersé : six bandes plates, sans dégradé.
    count = len(style.BEAM_COLORS)
    span = _FAN_BOTTOM - _FAN_TOP
    band = (span - _FAN_GAP * (count - 1)) / count
    painter.setPen(Qt.PenStyle.NoPen)
    for index, color in enumerate(style.BEAM_COLORS):
        top = _FAN_TOP + index * (band + _FAN_GAP)
        polygon = QPolygonF(
            [
                QPointF(_EXIT.x() - 0.4, _EXIT.y()),
                QPointF(_FAN_X, top),
                QPointF(_FAN_X, top + band),
            ]
        )
        painter.setBrush(QColor(color))
        painter.drawPolygon(polygon)

    # Contour du prisme par-dessus les faisceaux.
    prism = QPainterPath()
    prism.moveTo(_PRISM_APEX)
    prism.lineTo(_PRISM_RIGHT)
    prism.lineTo(_PRISM_LEFT)
    prism.closeSubpath()
    outline = QPen(QColor(style.TEXT), 2.8)
    outline.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(outline)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(prism)
    painter.restore()


def _draw_icon(painter: QPainter, size: float) -> None:
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    tile = QPainterPath()
    tile.addRoundedRect(QRectF(0.0, 0.0, size, size), size * 0.2, size * 0.2)
    painter.fillPath(tile, QColor(style.BG))
    painter.setPen(QPen(QColor(style.BORDER_STRONG), max(1.0, size * 0.025)))
    painter.drawPath(tile)
    inset = size * 0.07
    _draw_prism_mark(painter, QRectF(inset, inset, size - 2 * inset, size - 2 * inset))


def make_app_icon() -> QIcon:
    icon = QIcon()
    for size in (32, 48, 64, 128, 256):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        _draw_icon(painter, float(size))
        painter.end()
        icon.addPixmap(pixmap)
    return icon


class PrismMark(QWidget):
    """Prism logo used in the header (transparent background)."""

    def __init__(self, parent: QWidget | None = None, size: int = 40) -> None:
        super().__init__(parent)
        self._size = size
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        painter = QPainter(self)
        _draw_prism_mark(painter, QRectF(0.0, 0.0, float(self._size), float(self._size)))
        painter.end()
