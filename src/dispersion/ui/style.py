"""Visual tokens and Qt stylesheet — minimalist anthracite theme.

Palette alignée sur Ceramic Follow : anthracite neutre, texte blanc cassé,
accent ambre unique, aucun dégradé.
"""

from __future__ import annotations

from pathlib import Path

ICONS = (Path(__file__).resolve().parent.parent / "resources" / "icons").as_posix()

BG = "#1A1B1D"
SURFACE = "#1A1B1D"
INSET = "#121315"
SURFACE_2 = "#292B2E"
SURFACE_3 = "#33363A"
BORDER = "#2D2F32"
BORDER_STRONG = "#4A4D51"
TEXT = "#EDECE6"
MUTED = "#A4A6A7"
ACCENT = "#F2A361"
ACCENT_HOVER = "#F7B77D"
ACCENT_TEXT = "#1A130A"
SUCCESS = "#93BE9F"
DANGER = "#E28C7C"
INFO = "#D8C2A0"

# Couleurs du prisme (logo) — bandes plates, sans dégradé.
BEAM_COLORS = ["#E85D5D", "#F2A361", "#E9CE73", "#8FCB8A", "#5FA8E8", "#9B7BE0"]


STYLESHEET = f"""
* {{
    font-family: "Segoe UI", "Helvetica Neue", sans-serif;
    font-size: 13px;
    color: {TEXT};
}}
QMainWindow, QWidget#root {{
    background: {BG};
}}
QToolTip {{
    background: {SURFACE_2};
    color: {TEXT};
    border: 1px solid {BORDER_STRONG};
    padding: 5px 7px;
}}
QFrame[card="true"] {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 6px;
}}
QFrame[card="true"][dragActive="true"] {{
    border: 1px solid {ACCENT};
}}
QLabel#appTitle {{
    font-size: 20px;
    font-weight: 600;
    color: {TEXT};
}}
QLabel#appSubtitle {{
    font-size: 12px;
    color: {MUTED};
}}
QLabel#sectionTitle {{
    font-size: 10px;
    font-weight: 700;
    color: {MUTED};
}}
QLabel#fieldLabel {{
    font-size: 12px;
    color: {MUTED};
}}
QLabel#hint {{
    font-size: 11px;
    color: {MUTED};
}}
QLabel#metaValue {{
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 11px;
    color: {MUTED};
}}
QLabel#modelDescription {{
    font-size: 12px;
    color: #BEC0BE;
}}
QLabel#runtimeStatus {{
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 11px;
    color: {MUTED};
    padding: 2px 0;
}}
QLabel#runtimeStatus[state="ok"] {{
    color: {SUCCESS};
}}
QLabel#runtimeStatus[state="warn"] {{
    color: {ACCENT};
}}
QLabel#runtimeStatus[state="error"] {{
    color: {DANGER};
}}
QLabel#installedBadge {{
    font-size: 11px;
    font-weight: 600;
    color: {MUTED};
    padding: 2px 0;
}}
QLabel#installedBadge[state="ok"] {{
    color: {ACCENT};
}}
QLabel#installedBadge[state="warn"] {{
    color: {MUTED};
}}
QLabel#dropHint {{
    font-size: 13px;
    color: {MUTED};
    border: 1px dashed {BORDER_STRONG};
    border-radius: 6px;
    background: {INSET};
    padding: 20px;
}}
QLabel#statusLabel {{
    font-size: 12px;
    color: #C9C8C2;
}}
QLabel#counterLabel {{
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 11px;
    color: {MUTED};
}}
QPushButton {{
    background: {SURFACE_2};
    border: 1px solid {BORDER_STRONG};
    border-radius: 4px;
    padding: 7px 12px;
    color: {TEXT};
    font-weight: 500;
}}
QPushButton:hover {{
    background: {SURFACE_3};
    border-color: #5A5E63;
}}
QPushButton:pressed {{
    background: #232528;
}}
QPushButton:disabled {{
    color: #64676A;
    background: #1E2022;
    border-color: #2A2C2F;
}}
QPushButton#primaryButton {{
    background: {ACCENT};
    border: 1px solid {ACCENT};
    color: {ACCENT_TEXT};
    font-weight: 700;
    padding: 9px 18px;
}}
QPushButton#primaryButton:hover {{
    background: {ACCENT_HOVER};
    border-color: {ACCENT_HOVER};
}}
QPushButton#primaryButton:pressed {{
    background: #DC9050;
}}
QPushButton#primaryButton:disabled {{
    background: #3E372F;
    border-color: #3E372F;
    color: #8C8275;
}}
QPushButton#cancelButton {{
    background: transparent;
    border: 1px solid #4A3B38;
    color: #E6A79B;
}}
QPushButton#cancelButton:hover {{
    background: #262120;
    border-color: #6A4D47;
}}
QPushButton#cancelButton:disabled {{
    background: transparent;
    border-color: #2B2828;
    color: #62605E;
}}
QPushButton#ghostButton {{
    background: transparent;
    border: 1px solid transparent;
    color: {MUTED};
    padding: 6px 9px;
}}
QPushButton#ghostButton:hover {{
    background: {SURFACE_2};
    color: {TEXT};
    border-color: {BORDER};
}}
QPushButton#ghostButton:disabled {{
    color: #55585B;
    background: transparent;
    border-color: transparent;
}}
QLineEdit, QComboBox {{
    background: {INSET};
    border: 1px solid {BORDER};
    border-radius: 4px;
    padding: 6px 9px;
    color: {TEXT};
    selection-background-color: {ACCENT};
    selection-color: {ACCENT_TEXT};
    min-height: 19px;
}}
QLineEdit:focus, QComboBox:focus {{
    border-color: {ACCENT};
}}
QLineEdit:disabled, QComboBox:disabled {{
    color: #6C6F72;
    background: #18191B;
    border-color: #242628;
}}
QComboBox::drop-down {{
    border: none;
    width: 24px;
}}
QComboBox::down-arrow {{
    image: url("{ICONS}/chevron-down.svg");
    width: 12px;
    height: 12px;
    margin-right: 7px;
}}
QComboBox QAbstractItemView {{
    background: {SURFACE_2};
    color: {TEXT};
    border: 1px solid {BORDER_STRONG};
    border-radius: 4px;
    padding: 3px;
    outline: none;
    selection-background-color: #3B3E42;
    selection-color: {TEXT};
}}
QCheckBox {{
    spacing: 8px;
    color: {TEXT};
    padding: 2px 0;
}}
QCheckBox::indicator {{
    width: 15px;
    height: 15px;
    border-radius: 3px;
    border: 1px solid #5A5D61;
    background: {INSET};
}}
QCheckBox::indicator:hover {{
    border-color: {ACCENT};
}}
QCheckBox::indicator:checked {{
    image: url("{ICONS}/check.svg");
    background: {ACCENT};
    border: 1px solid {ACCENT};
}}
QCheckBox::indicator:disabled {{
    background: #202224;
    border-color: #2C2E31;
}}
QTableWidget {{
    background: transparent;
    alternate-background-color: transparent;
    border: none;
    gridline-color: transparent;
    outline: none;
    selection-background-color: #282A2D;
    selection-color: {TEXT};
}}
QTableWidget::item {{
    border: none;
    border-bottom: 1px solid #25272A;
    padding: 4px 8px;
}}
QTableWidget::item:selected {{
    background: #282A2D;
}}
QHeaderView {{
    background: transparent;
    border: none;
}}
QHeaderView::section {{
    background-color: {BG};
    color: {MUTED};
    border: none;
    border-bottom: 1px solid {BORDER};
    padding: 7px 8px;
    font-size: 10px;
    font-weight: 600;
    text-align: left;
}}
QMessageBox, QDialog {{
    background: {BG};
}}
QMessageBox QLabel {{
    color: {TEXT};
    min-width: 320px;
}}
QProgressBar {{
    background: {INSET};
    border: none;
    border-radius: 2px;
    height: 5px;
    max-height: 5px;
    text-align: center;
    color: transparent;
}}
QProgressBar::chunk {{
    background: {ACCENT};
    border-radius: 2px;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: #3A3D40;
    border-radius: 3px;
    min-height: 24px;
}}
QScrollBar::handle:vertical:hover {{
    background: #4A4D51;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 8px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: #3A3D40;
    border-radius: 3px;
    min-width: 24px;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}
QSplitter::handle {{
    background: transparent;
    width: 14px;
}}
"""
