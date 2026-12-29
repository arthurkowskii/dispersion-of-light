"""Export the vector prism logo to assets/icon.png and assets/logo.png.

Usage: uv run python scripts/export_logo.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRectF, Qt  # noqa: E402
from PySide6.QtGui import QPainter, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from dispersion.ui.widgets import _draw_icon, _draw_prism_mark  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SIZE = 512


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)  # noqa: F841 - required for painting
    assets = ROOT / "assets"
    assets.mkdir(exist_ok=True)

    icon = QPixmap(SIZE, SIZE)
    icon.fill(Qt.GlobalColor.transparent)
    painter = QPainter(icon)
    _draw_icon(painter, float(SIZE))
    painter.end()
    icon.save(str(assets / "icon.png"))

    mark = QPixmap(SIZE, SIZE)
    mark.fill(Qt.GlobalColor.transparent)
    painter = QPainter(mark)
    _draw_prism_mark(painter, QRectF(0.0, 0.0, float(SIZE), float(SIZE)))
    painter.end()
    mark.save(str(assets / "logo.png"))
    print(f"Logo écrit dans {assets}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
