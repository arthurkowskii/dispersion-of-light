"""Visual tokens and Qt stylesheet for the desktop UI."""

from __future__ import annotations

from pathlib import Path

ICONS = (Path(__file__).resolve().parent.parent / "resources" / "icons").as_posix()

BG = "#0D0F13"
SURFACE = "#141820"
SURFACE_2 = "#1B202B"
SURFACE_3 = "#232A37"
BORDER = "#29303E"
BORDER_STRONG = "#3A4458"
TEXT = "#ECEFF5"
MUTED = "#8C96A8"
ACCENT = "#FFB454"
ACCENT_HOVER = "#FFC676"
ACCENT_TEXT = "#1B1305"
SUCCESS = "#5FD0A0"
DANGER = "#FF7A7A"
INFO = "#6FB3FF"

SPECTRUM = ["#8B5CF6", "#4F8DFF", "#33D6C4", "#7ED957", "#FFD166", "#FF9F43", "#FF6B6B"]


STYLESHEET = f"""
* {{
    font-family: "Segoe UI", "Inter", "Helvetica Neue", sans-serif;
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
    padding: 6px 8px;
    border-radius: 6px;
}}
QFrame[card="true"] {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 14px;
}}
QFrame[card="true"][dragActive="true"] {{
    border: 2px solid {ACCENT};
    background: #171C24;
}}
QLabel#appTitle {{
    font-size: 23px;
    font-weight: 700;
    color: {TEXT};
}}
QLabel#appSubtitle {{
    font-size: 12px;
    color: {MUTED};
}}
QLabel#sectionTitle {{
    font-size: 11px;
    font-weight: 700;
    color: {MUTED};
    letter-spacing: 1px;
}}
QLabel#fieldLabel {{
    font-size: 12px;
    color: {MUTED};
}}
QLabel#hint {{
    font-size: 11px;
    color: {MUTED};
}}
QLabel#modelDescription {{
    font-size: 12px;
    color: #B8C0CE;
    line-height: 1.35;
}}
QLabel#chip {{
    background: {SURFACE_2};
    border: 1px solid {BORDER};
    border-radius: 11px;
    padding: 5px 11px;
    font-size: 11px;
    color: {MUTED};
}}
QLabel#chip[state="ok"] {{
    color: {SUCCESS};
    border-color: #2C5146;
    background: #12231F;
}}
QLabel#chip[state="warn"] {{
    color: {ACCENT};
    border-color: #5A4525;
    background: #251D10;
}}
QLabel#chip[state="error"] {{
    color: {DANGER};
    border-color: #5A2C2C;
    background: #251313;
}}
QLabel#installedBadge {{
    font-size: 11px;
    font-weight: 600;
    padding: 4px 9px;
    border-radius: 9px;
    background: {SURFACE_2};
    color: {MUTED};
    border: 1px solid {BORDER};
}}
QLabel#installedBadge[state="ok"] {{
    color: {SUCCESS};
    border-color: #2C5146;
    background: #12231F;
}}
QLabel#installedBadge[state="warn"] {{
    color: {ACCENT};
    border-color: #5A4525;
    background: #251D10;
}}
QLabel#dropHint {{
    font-size: 14px;
    color: #AAB4C4;
    border: 1px dashed {BORDER_STRONG};
    border-radius: 12px;
    background: #10141B;
    padding: 24px;
}}
QLabel#statusLabel {{
    font-size: 12px;
    color: #C5CCD8;
}}
QLabel#counterLabel {{
    font-size: 11px;
    color: {MUTED};
}}
QLabel#spectrumLegend {{
    font-size: 10px;
    color: {MUTED};
}}
QPushButton {{
    background: {SURFACE_2};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 8px 13px;
    color: {TEXT};
    font-weight: 500;
}}
QPushButton:hover {{
    background: {SURFACE_3};
    border-color: {BORDER_STRONG};
}}
QPushButton:pressed {{
    background: #2A3242;
}}
QPushButton:disabled {{
    color: #5D6677;
    background: #161A22;
    border-color: #222834;
}}
QPushButton#primaryButton {{
    background: {ACCENT};
    border: 1px solid {ACCENT};
    color: {ACCENT_TEXT};
    font-weight: 700;
    padding: 11px 20px;
    font-size: 13px;
}}
QPushButton#primaryButton:hover {{
    background: {ACCENT_HOVER};
    border-color: {ACCENT_HOVER};
}}
QPushButton#primaryButton:pressed {{
    background: #EAA445;
}}
QPushButton#primaryButton:disabled {{
    background: #43382A;
    border-color: #43382A;
    color: #93846C;
}}
QPushButton#cancelButton {{
    background: transparent;
    border: 1px solid #4A3333;
    color: #FFB0A8;
}}
QPushButton#cancelButton:hover {{
    background: #241619;
    border-color: #6B4242;
}}
QPushButton#cancelButton:disabled {{
    background: transparent;
    border-color: #2A2429;
    color: #5E5558;
}}
QPushButton#ghostButton {{
    background: transparent;
    border: 1px solid transparent;
    color: {MUTED};
    padding: 7px 10px;
}}
QPushButton#ghostButton:hover {{
    background: {SURFACE_2};
    color: {TEXT};
    border-color: {BORDER};
}}
QPushButton#ghostButton:disabled {{
    color: #4D5666;
    background: transparent;
    border-color: transparent;
}}
QLineEdit, QComboBox {{
    background: #0F131A;
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 7px 10px;
    color: {TEXT};
    selection-background-color: {ACCENT};
    selection-color: {ACCENT_TEXT};
    min-height: 19px;
}}
QLineEdit:focus, QComboBox:focus {{
    border-color: {ACCENT};
}}
QLineEdit:disabled, QComboBox:disabled {{
    color: #697285;
    background: #11151C;
    border-color: #202632;
}}
QComboBox::drop-down {{
    border: none;
    width: 26px;
}}
QComboBox::down-arrow {{
    image: url("{ICONS}/chevron-down.svg");
    width: 12px;
    height: 12px;
    margin-right: 8px;
}}
QComboBox QAbstractItemView {{
    background: {SURFACE_2};
    color: {TEXT};
    border: 1px solid {BORDER_STRONG};
    border-radius: 8px;
    padding: 4px;
    outline: none;
    selection-background-color: #2C3546;
    selection-color: {TEXT};
}}
QCheckBox {{
    spacing: 8px;
    color: {TEXT};
    padding: 3px 0;
}}
QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid {BORDER_STRONG};
    background: #0F131A;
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
    background: #202632;
    border-color: #2A3140;
}}
QTableWidget {{
    background: transparent;
    alternate-background-color: transparent;
    border: none;
    gridline-color: transparent;
    outline: none;
    selection-background-color: #222B3A;
    selection-color: {TEXT};
}}
QTableWidget::item {{
    border: none;
    border-bottom: 1px solid #1C222D;
    padding: 4px 8px;
}}
QTableWidget::item:selected {{
    background: #222B3A;
}}
QHeaderView {{
    background: {SURFACE};
    border: none;
}}
QHeaderView::section {{
    background-color: {SURFACE};
    color: {MUTED};
    border: none;
    border-bottom: 1px solid {BORDER};
    padding: 8px 8px;
    font-size: 11px;
    font-weight: 600;
    text-align: left;
}}
QMessageBox, QDialog {{
    background: {SURFACE};
}}
QMessageBox QLabel {{
    color: {TEXT};
    min-width: 320px;
}}
QProgressBar {{
    background: #0E1218;
    border: 1px solid #1F2632;
    border-radius: 4px;
    height: 8px;
    max-height: 8px;
    text-align: center;
    color: transparent;
}}
QProgressBar::chunk {{
    background: {ACCENT};
    border-radius: 3px;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: #303949;
    border-radius: 4px;
    min-height: 24px;
}}
QScrollBar::handle:vertical:hover {{
    background: #3E495D;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: #303949;
    border-radius: 4px;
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
