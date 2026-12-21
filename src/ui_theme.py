"""Shared visual system for the Analyzer's two PySide6 editions."""
from __future__ import annotations

from PySide6.QtGui import QFont


COLORS = {
    "canvas": "#F3F5F8",
    "surface": "#FFFFFF",
    "surface_subtle": "#F8FAFC",
    "ink": "#182230",
    "muted": "#657184",
    "faint": "#8792A1",
    "line": "#DCE2EA",
    "line_strong": "#C7D0DC",
    "accent": "#185ABC",
    "accent_hover": "#124B9F",
    "accent_soft": "#EAF1FC",
    "success": "#18794E",
    "success_soft": "#E9F5EE",
    "warning": "#8A5B00",
    "warning_soft": "#FFF4D8",
    "danger": "#B42332",
    "danger_soft": "#FCEDEE",
    "log_bg": "#F8FAFC",
}

APP_STYLESHEET = """
QMainWindow, QDialog, QWidget {
    background: #F3F5F8;
    color: #182230;
    font-family: "Segoe UI";
    font-size: 10pt;
}
QLabel { background: transparent; }
QLabel#PageTitle { color: #172233; font-size: 23pt; font-weight: 650; }
QLabel#PageSubtitle { color: #657184; font-size: 10.5pt; }
QLabel#SectionTitle { color: #1D2939; font-size: 12pt; font-weight: 650; }
QLabel#Helper, QLabel#Meta { color: #657184; font-size: 9pt; }
QLabel#Eyebrow { color: #657184; font-size: 8pt; font-weight: 700; letter-spacing: 1px; }
QLabel#SelectedCount { color: #185ABC; font-weight: 650; }
QLabel#StatusNote { color: #185ABC; background: #EAF1FC; border: 1px solid #D8E5F7; border-radius: 8px; padding: 8px 10px; font-weight: 600; }
QLabel#StatusBadge { border-radius: 10px; padding: 6px 12px; font-size: 8pt; font-weight: 700; letter-spacing: 1px; }
QLabel#StatusBadge[mode="ready"] { color: #18794E; background: #E9F5EE; border: 1px solid #C5E5D0; }
QLabel#StatusBadge[mode="scanning"] { color: #185ABC; background: #EAF1FC; border: 1px solid #C7D9F2; }
QLabel#StatusBadge[mode="warning"] { color: #8A5B00; background: #FFF4D8; border: 1px solid #F0D899; }
QLabel#StatusBadge[mode="error"] { color: #B42332; background: #FCEDEE; border: 1px solid #E7B5BA; }
QFrame#Card, QGroupBox#Card {
    background: #FFFFFF;
    border: 1px solid #DCE2EA;
    border-radius: 13px;
}
QGroupBox#Card { margin-top: 12px; padding: 17px 16px 13px; font-weight: 650; }
QGroupBox#Card::title { subcontrol-origin: margin; left: 15px; padding: 0 6px; color: #344054; }
QLineEdit, QComboBox, QSpinBox, QDateEdit {
    min-height: 22px;
    background: #FFFFFF;
    border: 1px solid #C7D0DC;
    border-radius: 8px;
    padding: 8px 10px;
    color: #182230;
    selection-background-color: #185ABC;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDateEdit:focus {
    border: 2px solid #185ABC;
    padding: 7px 9px;
}
QLineEdit:read-only { background: #F8FAFC; color: #475467; }
QLineEdit::placeholder { color: #8792A1; }
QComboBox::drop-down { border: 0; width: 28px; }
QComboBox QAbstractItemView {
    background: #FFFFFF; color: #182230; selection-background-color: #EAF1FC;
    border: 1px solid #DCE2EA; outline: 0; padding: 4px;
}
QPushButton, QToolButton {
    min-height: 24px;
    background: #FFFFFF;
    border: 1px solid #C7D0DC;
    border-radius: 8px;
    padding: 8px 13px;
    color: #263445;
    font-weight: 600;
}
QPushButton:hover, QToolButton:hover { background: #F3F7FD; border-color: #9CB5D7; }
QPushButton:pressed, QToolButton:pressed { background: #E7EEF8; }
QPushButton:focus, QToolButton:focus { border: 2px solid #185ABC; padding: 7px 12px; }
QPushButton:disabled, QToolButton:disabled { color: #98A2B3; background: #F2F4F7; border-color: #E4E7EC; }
QPushButton#PrimaryButton {
    background: #185ABC; border-color: #185ABC; color: #FFFFFF; padding: 10px 17px; font-weight: 700;
}
QPushButton#PrimaryButton:hover { background: #124B9F; border-color: #124B9F; }
QPushButton#PrimaryButton:disabled { background: #B7C7DF; border-color: #B7C7DF; color: #FFFFFF; }
QPushButton#QuietButton { background: transparent; border-color: transparent; color: #185ABC; }
QToolButton#DisclosureButton { background: transparent; border: 0; color: #185ABC; padding: 6px 0; text-align: left; }
QToolButton#DisclosureButton:hover { background: transparent; color: #124B9F; }
QPushButton#DangerButton { color: #B42332; }
QPushButton#DangerButton:hover { background: #FCEDEE; border-color: #E7B5BA; }
QCheckBox { spacing: 9px; color: #263445; }
QCheckBox::indicator { width: 21px; height: 21px; }
QRadioButton { spacing: 9px; }
QProgressBar { min-height: 8px; max-height: 8px; border: 0; border-radius: 4px; background: #E8EDF3; text-align: center; }
QProgressBar::chunk { border-radius: 4px; background: #185ABC; }
QTabWidget::pane { border: 1px solid #DCE2EA; border-radius: 12px; background: #FFFFFF; top: -1px; }
QTabBar::tab { background: transparent; color: #657184; padding: 10px 15px; margin-right: 4px; border-bottom: 2px solid transparent; font-weight: 600; }
QTabBar::tab:selected { color: #185ABC; border-bottom-color: #185ABC; }
QTabBar::tab:hover:!selected { color: #263445; background: #EAF1FC; border-radius: 7px 7px 0 0; }
QTableView, QTableWidget, QListView, QListWidget {
    background: #FFFFFF; alternate-background-color: #FAFBFD;
    border: 1px solid #DCE2EA; border-radius: 10px; gridline-color: #E9EDF2;
    selection-background-color: #EAF1FC; selection-color: #182230; outline: 0;
}
QTableView::item, QTableWidget::item, QListView::item, QListWidget::item { padding: 6px; border: 0; }
QTableView::item:selected, QTableWidget::item:selected, QListView::item:selected, QListWidget::item:selected { background: #EAF1FC; color: #182230; }
QHeaderView::section { background: #F6F8FB; color: #475467; padding: 10px 9px; border: 0; border-bottom: 1px solid #DCE2EA; font-weight: 650; }
QTextEdit, QPlainTextEdit {
    background: #F8FAFC; border: 1px solid #DCE2EA; border-radius: 9px;
    padding: 10px; color: #263445; selection-background-color: #D8E6FA;
    font-family: "Cascadia Mono", "Consolas", monospace; font-size: 9pt;
}
QScrollBar:vertical { background: transparent; width: 12px; margin: 3px; }
QScrollBar::handle:vertical { background: #C7D0DC; border-radius: 5px; min-height: 32px; }
QScrollBar::handle:vertical:hover { background: #9AA8BA; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: transparent; height: 12px; margin: 3px; }
QScrollBar::handle:horizontal { background: #C7D0DC; border-radius: 5px; min-width: 32px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QSplitter::handle { background: transparent; width: 12px; }
QToolTip { color: #FFFFFF; background: #253244; border: 0; padding: 6px 8px; border-radius: 5px; }
QStatusBar { color: #657184; background: #F3F5F8; border: 0; }
"""


def install_theme(widget) -> None:
    """Apply shared, restrained desktop styling and readable system typography."""
    widget.setStyleSheet(APP_STYLESHEET)
    font = QFont("Segoe UI")
    font.setPointSize(10)
    widget.setFont(font)
