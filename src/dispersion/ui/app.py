"""GUI entry point."""

from __future__ import annotations

import sys

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from dispersion.ui import style
from dispersion.ui.main_window import MainWindow
from dispersion.ui.widgets import make_app_icon


def apply_theme(app: QApplication) -> None:
    # Fusion honours the stylesheet consistently on Windows (the native Vista style
    # ignores several header/combobox rules).
    app.setStyle("Fusion")
    palette = app.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor(style.BG))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(style.TEXT))
    palette.setColor(QPalette.ColorRole.Base, QColor("#0F131A"))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(style.SURFACE))
    palette.setColor(QPalette.ColorRole.Text, QColor(style.TEXT))
    palette.setColor(QPalette.ColorRole.Button, QColor(style.SURFACE_2))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(style.TEXT))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(style.SURFACE_2))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(style.TEXT))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(style.ACCENT))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(style.ACCENT_TEXT))
    app.setPalette(palette)
    app.setStyleSheet(style.STYLESHEET)
    app.setWindowIcon(make_app_icon())


def main(argv: list[str] | None = None) -> int:
    app = QApplication.instance()
    if app is None:
        app = QApplication(list(argv) if argv is not None else sys.argv)
    app.setApplicationName("Dispersion of Light")
    app.setApplicationDisplayName("Dispersion of Light")
    app.setOrganizationName("Dispersion of Light")
    apply_theme(app)
    window = MainWindow()
    window.show()
    return int(app.exec())


if __name__ == "__main__":
    raise SystemExit(main())
