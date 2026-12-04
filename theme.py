"""Astro Skull palette, surfaces and Windows window chrome."""

import ctypes
import re
import sys
from pathlib import Path
from functools import lru_cache
from xml.etree import ElementTree

import floyd_theme
import puebla_theme

from PySide6.QtCore import Qt, QEvent, QObject, QRect, QSize
from PySide6.QtGui import QColor, QIcon, QPalette, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtSvgWidgets import QSvgWidget
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QToolButton, QWidget

ASSETS = Path(__file__).resolve().parent / "assets"


THEMES = {
    "astro": ("Astro Skull", "astro-skull.webp", "wordmark.svg", "reader.ico"),
    "prisma": ("Prisma", "pink-floyd/prism.webp", "pink-floyd/wordmark.svg", "pink-floyd/prism.ico"),
    "puebla": ("Puebla FC", "puebla/hero.svg", "puebla/wordmark.svg", "puebla/crest.ico"),
    "flcl": ("FLCL · Primera temporada", "flcl/hero.webp", "flcl/wordmark.svg", "flcl/mark.svg"),
}

FLCL_COLORS = {
    "#10151c": "#101e23", "#191f28": "#192e33", "#151b23": "#15272e",
    "#1a2029": "#192e33", "#252d37": "#254049", "#48525c": "#47656a",
    "#ebad76": "#ffc570", "#ffca91": "#ffd89a", "#edac73": "#f89085",
    "#eda66c": "#ff9787", "#ffe3bb": "#fff1d2", "#514034": "#355655",
    "#4b3a2f": "#355655", "#e1d4be": "#dde9db", "#ffbc79": "#ffc18b",
}


def active_theme():
    app = QApplication.instance()
    return (app.property("libraryTheme") if app else None) or "astro"


def is_floyd():
    return active_theme() == "prisma"


def is_puebla():
    return active_theme() == "puebla"


def theme_color(color):
    if is_puebla():
        return puebla_theme.color(color)
    if active_theme() == "flcl":
        return FLCL_COLORS.get(color, color)
    return floyd_theme.color(color) if is_floyd() else color


def cover_art():
    return ASSETS / THEMES[active_theme()][1]


def brand_wordmark():
    path = ASSETS / THEMES[active_theme()][2]
    mark = QSvgWidget(str(path))
    if not mark.renderer().isValid():
        fallback = QLabel("B-Library")
        fallback.setObjectName("brand")
        return fallback
    mark.setFixedSize(mark.renderer().defaultSize())
    mark.setAccessibleName("B-Library")
    return mark


# One 24-unit outline per action. Render the same silhouette for every interaction state.
@lru_cache(maxsize=1)
def outlines():
    return {
        p.attrib["id"]: p.attrib["d"]
        for p in ElementTree.parse(ASSETS / "controls.svg")
        .getroot()
        .iter("{http://www.w3.org/2000/svg}path")
    }


@lru_cache(maxsize=None)
def glyph(name, tone="idle"):
    colors = {
        "idle": "#e1d4be",
        "gold": "#ffd05c",
        "mint": "#90d8c2",
        "hover": "#fff2d7",
        "active": "#ffbc79",
        "disabled": "#858c97",
        "ink": "#241c19",
    }
    colors[tone] = theme_color(colors[tone])
    fill = colors[tone] if name == "favorite" and tone == "gold" else "none"
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="{outlines()[name]}" fill="{fill}" stroke="{colors[tone]}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>'
    pm = QPixmap(80, 80)
    pm.fill(Qt.transparent)
    painter = QPainter(pm)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    icon = QIcon()
    for mode in (QIcon.Normal, QIcon.Active, QIcon.Selected, QIcon.Disabled):
        icon.addPixmap(pm, mode)
    return icon


class SearchField(QLineEdit):
    def __init__(self, placeholder):
        super().__init__()
        self.setObjectName("searchField")
        self.setPlaceholderText(placeholder)
        self.setAccessibleName(placeholder.rstrip("…"))
        self.setTextMargins(23, 0, 23, 0)
        self.clear_button = QToolButton(self)
        self.clear_button.setObjectName("searchClear")
        self.clear_button.setAccessibleName("Limpiar búsqueda")
        self.clear_button.setToolTip(self.clear_button.accessibleName())
        self.clear_button.setFixedSize(24, 24)
        self.clear_button.setIconSize(QSize(15, 15))
        self.clear_button.setIcon(glyph("close"))
        self.clear_button.setFocusPolicy(Qt.NoFocus)
        self.clear_button.setCursor(Qt.PointingHandCursor)
        self.clear_button.clicked.connect(self.clear_search)
        self.clear_button.hide()
        self.textChanged.connect(lambda text: self.clear_button.setVisible(bool(text)))
        self.position_controls()

    def clear_search(self):
        self.clear()
        self.setFocus(Qt.MouseFocusReason)

    def position_controls(self):
        button = self.clear_button
        left = 5 if self.isRightToLeft() else self.width() - button.width() - 5
        button.move(left, (self.height() - button.height()) // 2)

    def paintEvent(self, event):
        super().paintEvent(event)
        size = 17
        left = self.width() - 11 - size if self.isRightToLeft() else 11
        tone = "active" if self.hasFocus() else "idle"
        painter = QPainter(self)
        glyph("search", tone).paint(painter, QRect(left, (self.height() - size) // 2, size, size))
        painter.end()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.LayoutDirectionChange:
            self.position_controls()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.position_controls()


class ButtonGlyph(QObject):
    def __init__(self, button, name):
        super().__init__(button)
        self.button, self.name = button, name
        self.hover = False
        self.pressed = False
        button.setIconSize(QSize(17, 17))
        button.setCursor(Qt.PointingHandCursor)
        button.installEventFilter(self)
        button.toggled.connect(self.refresh)
        button.pressed.connect(self.press)
        button.released.connect(self.release)
        self.refresh()

    def press(self):
        self.pressed = True
        self.refresh()

    def release(self):
        self.pressed = False
        self.refresh()

    def refresh(self, *_):
        if not self.button.isEnabled():
            tone = "disabled"
        elif self.button.objectName() == "primary":
            tone = "ink"
        elif self.pressed or self.button.isChecked():
            tone = "active"
        else:
            tone = "hover" if self.hover else "idle"
        self.button.setIcon(glyph(self.name, tone))

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind in (QEvent.Enter, QEvent.Leave, QEvent.EnabledChange):
            if kind != QEvent.EnabledChange:
                self.hover = kind == QEvent.Enter
            self.refresh()
        return False


STYLE = """
QWidget { color:#eee9df; font-family:'Segoe UI'; font-size:10pt; }
QMainWindow,QDialog,QMessageBox,QFileDialog,QWidget#body {background:#10151c;}
QFrame#tourCard {background:#202631;border:1px solid #967557;border-top:3px solid #edac73;border-radius:10px;}
QLabel#tourCounter {color:#ffca99;font-weight:600;}
QFrame#bar {background:#191f28;border:1px solid #303841;border-radius:10px;}
QFrame#panel,QWidget#folders {background:#1a2029;border:1px solid #323b46;border-radius:9px;}
QLabel {background:transparent;}
QFrame#converterHeader {background:#282635;border:1px solid #51495f;border-left:4px solid #baa4e0;border-radius:6px;}
QPushButton#converterTab {background:#322d41;color:#e9dbff;border:1px solid #776787;border-radius:6px;padding:4px 10px;font-weight:bold;}
QPushButton#converterTab:hover,QPushButton#converterTab:checked {background:#4c405f;color:#f5edff;border-color:#c2aade;}
QPushButton#pdfTab {background:#392d26;color:#ffe0b9;border:1px solid #a07751;border-radius:6px;padding:4px 18px;font-weight:bold;}
QPushButton#pdfTab:hover,QPushButton#pdfTab:checked {background:#624731;color:#fff1d8;border-color:#f1bf8e;}
QFrame#pdfHeader {background:#302b2a;border:1px solid #54463a;border-left:4px solid #e6b97d;border-radius:6px;}
QLabel#pdfTitle {color:#ffe1b2;font-size:15pt;font-weight:700;}
QFrame#pdfDesk {background:#23252b;border:1px solid #51483e;border-radius:8px;}
QPushButton#studioTab {background:#233736;color:#a1f2da;border:1px solid #4f897d;border-radius:6px;padding:4px 18px;font-weight:bold;}
QPushButton#studioTab:hover,QPushButton#studioTab:checked {background:#34594f;color:#e0fff4;border-color:#86dfc1;}
QWidget#letteringStudio {background:#191924;}
QFrame#studioHeader {background:#29283a;border:1px solid #49465e;border-left:4px solid #85dbbd;border-radius:6px;}
QLabel#studioTitle {color:#d8ffed;font-family:'Segoe UI';font-size:15pt;font-weight:700;}
QFrame#studioCover {background:#20212b;border:1px solid #484753;border-radius:8px;}
QPushButton#studioStart {background:#9be3c8;color:#12251f;border-color:#9be3c8;font-weight:600;}
QPushButton#studioStart:hover {background:#b6f3d9;}
QWidget#letteringStudio QPushButton:checked {background:#28483f;color:#b1f1d8;border-color:#6bc4a4;}
QLabel#brand {font-family:'Segoe UI';font-size:17pt;font-weight:700;color:#fff0d6;}
QLabel#section {font-size:14pt;font-weight:600;color:#f3e6ce;}
QLabel#caption,QLabel#authorCredit {font-size:9pt;color:#b5babf;}
QLabel#title {font:bold 31pt Georgia;color:#fff0d7;}
QTabWidget::pane {border:0;background:#10151c;}
QTabBar {background:transparent;}
QTabBar::tab {background:transparent;color:#bcc2cb;border:0;border-bottom:2px solid #313943;padding:9px 17px;margin-right:4px;}
QTabBar::tab:hover {background:#232b35;color:#fff0d7;}
QTabBar::tab:selected {background:#242830;color:#ffe3bb;border-bottom:3px solid #eda66c;}
QPushButton,QToolButton,QComboBox,QSpinBox {background:#252d37;color:#e7e5df;border:1px solid #48525c;border-radius:6px;padding:5px 10px;min-height:19px;}
QPushButton:hover,QToolButton:hover,QComboBox:hover {background:#333c47;border-color:#a09683;color:#fff5df;}
QPushButton:checked,QPushButton:pressed {background:#42342b;border-color:#d89c69;color:#ffe1b6;}
QPushButton:checked:hover {background:#514034;}
QPushButton#primary {background:#ebad76;color:#211a17;border-color:#ebad76;font-weight:600;}
QPushButton#primary:hover {background:#ffca91;border-color:#ffdaa8;}
QPushButton#primary:pressed {background:#cf8f59;}
QPushButton:disabled,QComboBox:disabled {background:#1b2129;color:#89909a;border-color:#323b44;}
QPushButton:focus,QComboBox:focus,QLineEdit:focus,QTreeView:focus,QListView:focus,QTabBar::tab:focus {border-color:#f5bd85;}
QPushButton#primary:focus {border:2px solid #fff4df;padding:4px 9px;}
QLineEdit,QPlainTextEdit,QTreeView,QListView {background:#151b23;border:1px solid #343e49;border-radius:7px;padding:4px;selection-background-color:#514034;selection-color:#fff1dc;}
QLineEdit {padding:6px 9px;}
QLineEdit#searchField {padding:5px 10px;min-height:20px;border-radius:8px;placeholder-text-color:#a0aab8;}
QLineEdit#searchField:hover {background:#1a222d;border-color:#4d5b6b;}
QLineEdit#searchField:focus {background:#1c232d;border-color:#e2a978;}
QToolButton#searchClear {background:transparent;border:0;padding:0;min-width:0;min-height:0;}
QToolButton#searchClear:hover {background:#333c47;border-radius:5px;}
QTreeView::item,QListWidget::item {padding:4px 2px;min-height:20px;}
QTreeView::item:hover,QListView::item:hover {background:#29343e;}
QTreeView::item:selected,QListView::item:selected {background:#4b3a2f;color:#ffe1b8;}
QToolButton#shelfMark {background:transparent;border:1px solid transparent;border-radius:4px;padding:0;min-height:18px;}
QToolButton#shelfMark:focus {border-color:#ad9275;}
QToolButton#shelfMark:pressed {background:#383a40;border-color:#ad9275;}
QTreeWidget#folderTree {border:none;background:transparent;padding:0;}
QTreeWidget#folderTree::item:!selected:hover {background:transparent;}
QHeaderView::section {background:#202732;color:#bdc6ce;border:0;border-bottom:1px solid #35404a;padding:6px;font-weight:600;}
QMenu,QComboBox QAbstractItemView,QToolTip {background:#222a34;color:#eee9df;border:1px solid #535b62;padding:4px;}
QMenu::item {padding:7px 18px;} QMenu::item:selected {background:#504031;color:#ffe5c1;}
QMenu::item:disabled {color:#878d94;} QMenu::separator {height:1px;background:#3c454d;margin:4px 8px;}
QScrollArea {background:#090d12;border:0;}
QScrollBar:vertical {background:#151b22;width:10px;} QScrollBar:horizontal {background:#151b22;height:10px;}
QScrollBar::handle {background:#4d5962;border-radius:4px;min-height:18px;min-width:18px;}
QScrollBar::handle:hover {background:#767c7c;}
QScrollBar::add-line,QScrollBar::sub-line {width:0;height:0;}
QSplitter::handle {background:#10151c;}
QProgressBar {background:#29313a;border:0;max-height:4px;} QProgressBar::chunk {background:#edac73;}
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
            background, foreground = (0x000000, 0xEEEEEE) if is_floyd() else (0x1C1510, 0xB4D9E7)
            if is_puebla():
                background, foreground = 0x351F0D, 0xFFF4EA
            for attribute, value in ((20, 1), (35, background), (36, foreground)):
                color = ctypes.c_uint(value)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(color), 4)
        return False


def apply_theme(app: QApplication, name="astro"):
    name = name if name in THEMES else "astro"
    app.setProperty("libraryTheme", name)
    pink_floyd, puebla = is_floyd(), is_puebla()
    glyph.cache_clear()
    app.setStyle("Fusion")
    palette = QPalette()
    for role, color in (
        ("Window", "#10151c"),
        ("WindowText", "#eeeada"),
        ("Base", "#151b23"),
        ("AlternateBase", "#1d242d"),
        ("Text", "#eeeada"),
        ("Button", "#252d37"),
        ("ButtonText", "#eeeada"),
        ("Highlight", "#504031"),
        ("HighlightedText", "#fff3d6"),
    ):
        palette.setColor(getattr(QPalette.ColorRole, role), QColor(theme_color(color)))
    app.setPalette(palette)
    style = STYLE
    if name != "astro":
        style = re.sub(r"#[0-9a-fA-F]{6}\b", lambda m: theme_color(m[0]), style)
    if pink_floyd:
        style += floyd_theme.STYLE.replace("@grooves@", (ASSETS / "pink-floyd/grooves.svg").as_posix())
    if puebla:
        style += puebla_theme.STYLE
    if name == "flcl":
        style += "QLabel#title {font:italic bold 31pt 'Segoe UI';color:#fff2cc;} QFrame#bar {border-bottom:2px solid #f39083;} QTabBar::tab:selected {background:#264149;border-bottom-color:#ff9582;}"
    app.setStyleSheet(style)
    app.setWindowIcon(QIcon(str(ASSETS / THEMES[name][3])))
    if not hasattr(app, "chrome"):
        app.chrome = WindowChrome(app)
        app.installEventFilter(app.chrome)
