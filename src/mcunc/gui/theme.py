"""Тема Desktop GUI: палітри «світла» і «темна», таблиця стилів Qt (QSS) і кольори графіків."""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication


@dataclass(frozen=True)
class Palette:
    name: str
    window: str
    surface: str
    surface_alt: str
    border: str
    text: str
    text_muted: str
    accent: str
    accent_hover: str
    accent_text: str
    success: str
    warning: str
    danger: str
    sidebar: str
    sidebar_text: str
    sidebar_active: str
    series: tuple[str, ...]


LIGHT = Palette(
    name="light",
    window="#f4f6fa",
    surface="#ffffff",
    surface_alt="#f0f3f8",
    border="#dde3ec",
    text="#1b2430",
    text_muted="#637083",
    accent="#2f6fed",
    accent_hover="#245bd0",
    accent_text="#ffffff",
    success="#1f9d61",
    warning="#c47f0a",
    danger="#d64545",
    sidebar="#ffffff",
    sidebar_text="#41506a",
    sidebar_active="#e9f0ff",
    series=("#2f6fed", "#f08c2e", "#1f9d61", "#a855f7", "#d64545", "#0ea5b7", "#7c8799", "#e05d9a"),
)

DARK = Palette(
    name="dark",
    window="#11151c",
    surface="#1a2029",
    surface_alt="#222a35",
    border="#2c3644",
    text="#e7ecf3",
    text_muted="#9aa6b8",
    accent="#5b8cff",
    accent_hover="#7aa2ff",
    accent_text="#0d1117",
    success="#3fbf7f",
    warning="#e0a23a",
    danger="#f06b6b",
    sidebar="#151a22",
    sidebar_text="#b4bfcf",
    sidebar_active="#24304a",
    series=("#5b8cff", "#f5a454", "#3fbf7f", "#c084fc", "#f06b6b", "#22c3d6", "#9aa6b8", "#f472b6"),
)


def arrow_files(p: Palette) -> dict[str, str]:
    """SVG-стрілки для комбобоксів і спінбоксів у кольорі теми (QSS приймає лише шляхи до файлів)."""
    from mcunc.gui.icons import svg

    folder = Path(tempfile.gettempdir()) / f"mcunc-theme-{p.name}"
    folder.mkdir(parents=True, exist_ok=True)
    files = {}
    for key in ("up", "down"):
        path = folder / f"chevron-{key}.svg"
        data = svg(f"chevron-{key}", p.text_muted, 2.4)
        if not path.exists() or path.read_bytes() != data:
            path.write_bytes(data)
        files[key] = path.as_posix()
    return files


def stylesheet(p: Palette, arrows: dict[str, str] | None = None) -> str:
    arrows = arrows or {"up": "", "down": ""}
    return f"""
QWidget {{ color: {p.text}; font-size: 10pt; }}
QMainWindow, QWidget#Page, QScrollArea, QScrollArea > QWidget > QWidget {{ background: {p.window}; }}
QFrame#Sidebar {{ background: {p.sidebar}; border-right: 1px solid {p.border}; }}
QLabel#AppTitle {{ font-size: 12pt; font-weight: 700; color: {p.text}; }}
QLabel#AppSubtitle {{ color: {p.text_muted}; font-size: 8.5pt; }}
QPushButton#NavButton {{
    text-align: left; padding: 9px 14px; border: none; border-radius: 8px;
    color: {p.sidebar_text}; background: transparent; font-weight: 500;
}}
QPushButton#NavButton:hover {{ background: {p.surface_alt}; }}
QPushButton#NavButton:checked {{ background: {p.sidebar_active}; color: {p.accent}; font-weight: 600; }}
QFrame#Card {{ background: {p.surface}; border: 1px solid {p.border}; border-radius: 12px; }}
QLabel#CardTitle {{ font-size: 11pt; font-weight: 600; }}
QLabel#CardHint, QLabel#Muted {{ color: {p.text_muted}; }}
QLabel#PageTitle {{ font-size: 17pt; font-weight: 700; }}
QLabel#PageSubtitle {{ color: {p.text_muted}; }}
QLabel#KpiValue {{ font-size: 17pt; font-weight: 700; }}
QLabel#KpiLabel {{ color: {p.text_muted}; font-size: 9pt; }}
QLabel#KpiHint {{ color: {p.text_muted}; font-size: 8.5pt; }}
QLabel#Badge {{ border-radius: 9px; padding: 2px 10px; font-weight: 600; font-size: 8.5pt; }}
QFrame#Banner {{ border-radius: 10px; padding: 4px; }}
QPushButton {{
    background: {p.surface}; border: 1px solid {p.border}; border-radius: 8px; padding: 7px 14px;
}}
QPushButton:hover {{ border-color: {p.accent}; }}
QPushButton:disabled {{ color: {p.text_muted}; background: {p.surface_alt}; }}
QPushButton#Primary {{
    background: {p.accent}; color: {p.accent_text}; border: none; font-weight: 600; padding: 9px 18px;
}}
QPushButton#Primary:hover {{ background: {p.accent_hover}; }}
QPushButton#Primary:disabled {{ background: {p.border}; color: {p.text_muted}; }}
QPushButton#Danger {{ color: {p.danger}; border-color: {p.danger}; }}
QPushButton#Segment {{ border-radius: 0; padding: 7px 16px; }}
QPushButton#Segment:checked {{ background: {p.accent}; color: {p.accent_text}; border-color: {p.accent}; }}
QPushButton#SegmentFirst {{ border-top-right-radius: 0; border-bottom-right-radius: 0; padding: 7px 16px; }}
QPushButton#SegmentLast {{ border-top-left-radius: 0; border-bottom-left-radius: 0; padding: 7px 16px; }}
QPushButton#SegmentFirst:checked, QPushButton#SegmentLast:checked {{
    background: {p.accent}; color: {p.accent_text}; border-color: {p.accent};
}}
QPushButton#IconButton {{ padding: 6px; border-radius: 8px; }}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit {{
    background: {p.surface}; border: 1px solid {p.border}; border-radius: 7px; padding: 5px 8px;
    selection-background-color: {p.accent}; selection-color: {p.accent_text};
}}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{ border-color: {p.accent}; }}
QComboBox::drop-down {{ border: none; width: 24px; }}
QComboBox::down-arrow {{ image: url("{arrows['down']}"); width: 12px; height: 12px; }}
QAbstractSpinBox {{ padding-right: 22px; }}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{
    subcontrol-origin: border; width: 20px; border: none; background: transparent;
}}
QAbstractSpinBox::up-button {{ subcontrol-position: top right; margin-top: 3px; }}
QAbstractSpinBox::down-button {{ subcontrol-position: bottom right; margin-bottom: 3px; }}
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover {{ background: {p.surface_alt}; }}
QAbstractSpinBox::up-arrow {{ image: url("{arrows['up']}"); width: 10px; height: 10px; }}
QAbstractSpinBox::down-arrow {{ image: url("{arrows['down']}"); width: 10px; height: 10px; }}
QAbstractSpinBox::up-arrow:disabled, QAbstractSpinBox::down-arrow:disabled {{ image: none; }}
QComboBox QAbstractItemView {{ background: {p.surface}; border: 1px solid {p.border}; }}
QCheckBox {{ spacing: 8px; }}
QTableWidget, QTableView {{
    background: {p.surface}; border: 1px solid {p.border}; border-radius: 8px;
    gridline-color: {p.border}; alternate-background-color: {p.surface_alt};
}}
QHeaderView::section {{
    background: {p.surface_alt}; color: {p.text_muted}; border: none; border-bottom: 1px solid {p.border};
    padding: 6px 8px; font-weight: 600;
}}
QTableCornerButton::section {{ background: {p.surface_alt}; border: none; }}
QProgressBar {{
    background: {p.surface_alt}; border: none; border-radius: 6px; height: 12px; text-align: center;
    color: {p.text};
}}
QProgressBar::chunk {{ background: {p.accent}; border-radius: 6px; }}
QTabWidget::pane {{ border: 1px solid {p.border}; border-radius: 10px; background: {p.surface}; top: -1px; }}
QTabBar::tab {{ padding: 7px 14px; margin-right: 4px; border: none; color: {p.text_muted}; }}
QTabBar::tab:selected {{ color: {p.accent}; border-bottom: 2px solid {p.accent}; font-weight: 600; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {p.border}; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {p.border}; border-radius: 4px; min-width: 30px; }}
QToolTip {{ background: {p.surface}; color: {p.text}; border: 1px solid {p.border}; padding: 4px; }}
QStatusBar {{ background: {p.surface}; border-top: 1px solid {p.border}; color: {p.text_muted}; }}
QListWidget {{ background: {p.surface}; border: 1px solid {p.border}; border-radius: 8px; }}
QMenu {{ background: {p.surface}; border: 1px solid {p.border}; }}
QMenu::item:selected {{ background: {p.sidebar_active}; }}
"""


def apply(app: QApplication, p: Palette) -> None:
    app.setStyle("Fusion")
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor(p.window))
    pal.setColor(QPalette.ColorRole.Base, QColor(p.surface))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor(p.surface_alt))
    pal.setColor(QPalette.ColorRole.Text, QColor(p.text))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(p.text))
    pal.setColor(QPalette.ColorRole.Button, QColor(p.surface))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor(p.text))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(p.accent))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor(p.accent_text))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(p.text_muted))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(p.surface))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor(p.text))
    app.setPalette(pal)
    font = QFont(app.font())
    for family in ("Segoe UI", "Inter", "Noto Sans", "DejaVu Sans"):
        if family in _families():
            font.setFamily(family)
            break
    font.setPointSizeF(10.0)
    app.setFont(font)
    app.setStyleSheet(stylesheet(p, arrow_files(p)))


def _families() -> set[str]:
    from PySide6.QtGui import QFontDatabase

    return set(QFontDatabase.families())
