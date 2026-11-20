"""Astro Skull palette, surfaces and Windows window chrome."""

import ctypes
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QEvent, QObject
from PySide6.QtGui import QColor, QIcon, QPalette
from PySide6.QtWidgets import QApplication, QWidget

ASSETS = Path(__file__).resolve().parent / "assets"
STYLE = """
QWidget { color:#eeeada; font-family:'Segoe UI'; font-size:10pt; }
QTabWidget::pane {border:1px solid #34484b;background:#0e171b;}
QTabBar::tab {background:#19282c;color:#c3d1c6;padding:7px 14px;}
QTabBar::tab:selected {background:#314746;color:#fff0cf;border-bottom:2px solid #bdcda5;}
QMainWindow, QDialog, QMessageBox, QFileDialog, QWidget#body {background:#0e171b;}
QFrame#bar, QFrame#panel {background:#19282c; border:1px solid #34484b; border-radius:7px;}
QLabel { background:transparent; }
QLabel#brand {font-size:15pt;font-weight:700;color:#e7d9b4;}
QLabel#section {font-size:13pt;font-weight:600;color:#dfcfab;}
QLabel#title {font: bold 32pt Georgia;color:#fff0c8;}
QPushButton,QToolButton,QComboBox,QSpinBox {background:#283b3d;border:1px solid #405659;border-radius:5px;padding:5px 9px;}
QPushButton:hover,QToolButton:hover,QComboBox:hover {background:#384d4c;border-color:#869b86;}
QPushButton:checked,QPushButton#primary {background:#c4d8b6;color:#132124;border-color:#c4d8b6;}
QPushButton:disabled {color:#718483;background:#1c2a2d;}
QPushButton:focus,QLineEdit:focus,QComboBox:focus {border-color:#cbad78;}
QPushButton#card {text-align:left;padding:8px;background:#1b2a30;}
QLineEdit,QPlainTextEdit,QTreeView,QListView {background:#132125;border:1px solid #3e5052;border-radius:5px;padding:4px;selection-background-color:#51695e;selection-color:#fff3d6;}
QHeaderView::section {background:#26383c;color:#d4dfc7;border:0;padding:5px;text-align:left;}
QMenu,QComboBox QAbstractItemView,QToolTip {background:#1e3034;color:#f0eddb;border:1px solid #536965;}
QMenu::item {padding:6px 18px;} QMenu::item:selected {background:#49615b;}
QScrollArea {background:#0d1418;border:0;}
QScrollBar:vertical {background:#122024;width:12px;} QScrollBar:horizontal {background:#122024;height:12px;}
QScrollBar::handle {background:#49615e;border-radius:4px;min-height:18px;min-width:18px;}
QScrollBar::add-line,QScrollBar::sub-line {width:0;height:0;}
QProgressBar {background:#253638;border:0;max-height:3px;} QProgressBar::chunk {background:#bdcda5;}
"""


class WindowChrome(QObject):
    def eventFilter(self, obj, event):
        if (
            sys.platform == "win32"
            and event.type() == QEvent.Type.Show
            and isinstance(obj, QWidget)
            and obj.isWindow()
            and obj.windowType() in (Qt.Window, Qt.Dialog, Qt.Sheet)
        ):
            hwnd = ctypes.c_void_p(int(obj.winId()))
            for attribute, value in ((20, 1), (35, 0x292018), (36, 0xB4D9E7)):
                color = ctypes.c_uint(value)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(color), 4)
        return False


def apply_theme(app: QApplication):
    app.setStyle("Fusion")
    palette = QPalette()
    for role, color in (
        ("Window", "#0e171b"),
        ("WindowText", "#eeeada"),
        ("Base", "#132125"),
        ("AlternateBase", "#1e3034"),
        ("Text", "#eeeada"),
        ("Button", "#283b3d"),
        ("ButtonText", "#eeeada"),
        ("Highlight", "#51695e"),
        ("HighlightedText", "#fff3d6"),
    ):
        palette.setColor(getattr(QPalette.ColorRole, role), QColor(color))
    app.setPalette(palette)
    app.setStyleSheet(STYLE)
    app.setWindowIcon(QIcon(str(ASSETS / "reader.ico")))
    app.chrome = WindowChrome(app)
    app.installEventFilter(app.chrome)
