"""Azul y blanco de La Franja para la edición Puebla de B-Library."""

from functools import lru_cache

from PySide6.QtGui import QColor, qGray

COLORS = {
    "#10151c": "#091a2d",
    "#151b23": "#10253b",
    "#252d37": "#203c58",
    "#48525c": "#516d85",
    "#333c47": "#2b4e6c",
    "#1a222d": "#19364f",
    "#1c232d": "#1c3c59",
    "#29343e": "#244866",
    "#ffd05c": "#ffd05c",
    "#90d8c2": "#90d8c2",
    "#ebad76": "#7ac9ff",
    "#ffca91": "#a2dbff",
    "#ffbc79": "#93d4ff",
    "#edac73": "#65bafb",
    "#eda66c": "#62bbff",
    "#efb278": "#82cfff",
    "#f5bd85": "#a6dafa",
    "#e2a978": "#7dc9ff",
    "#ffe3bb": "#e0f2ff",
    "#514034": "#174475",
    "#4b3a2f": "#193e66",
    "#504031": "#1d4572",
}


@lru_cache(maxsize=None)
def color(original):
    if original in COLORS:
        return COLORS[original]
    value = qGray(QColor(original).rgb())
    tint = round(14 * (1 - abs(value - 104) / 152))
    return QColor(max(0, value - tint // 2), value, min(255, value + tint)).name()


STYLE = """
QFrame#bar {background:#102744;border:1px solid #345675;border-bottom:2px solid #689bc1;}
QFrame#panel,QWidget#folders {background:#132338;border:1px solid #334c65;}
QFrame#studioHeader,QFrame#pdfHeader,QFrame#converterHeader {background:#183552;border:1px solid #365d80;border-left:4px solid #accfe6;}
QPushButton#primary {background:#e2edf6;color:#102c4d;border-color:#b1cbe0;}
QPushButton#primary:hover {background:#ffffff;border-color:#ffffff;}
QPushButton#primary:pressed {background:#b0cee5;}
QFrame#libraryHero QLabel {color:#183751;}
QFrame#libraryHero QLabel#title {font: bold 31pt 'Segoe UI';color:#102d51;}
QFrame#libraryHero QPushButton#primary {background:#c4dff2;color:#0e2c4b;border-color:#739cb9;}
QFrame#libraryHero QPushButton#primary:hover {background:#d7edfc;border-color:#466e93;}
QTabBar::tab:hover {background:#203f5d;color:#ffffff;}
QPushButton#studioTab,QPushButton#pdfTab,QPushButton#converterTab {background:#17334e;color:#e1eff9;border-color:#416582;}
QPushButton#studioTab:hover,QPushButton#pdfTab:hover,QPushButton#converterTab:hover {background:#284e70;border-color:#8bbada;}

QTabBar::tab:selected {background:#142d49;color:#f3f9ff;border-bottom-color:#6cc4ff;}
QPushButton#studioTab:checked,QPushButton#pdfTab:checked,QPushButton#converterTab:checked {
    background:#1c4d7a;border-color:#86cef9;color:#f1f9ff;
}
QPushButton#primary:disabled {background:#182637;color:#94acc1;border-color:#3d566d;}
"""
