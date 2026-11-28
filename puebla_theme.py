"""Azul y blanco de La Franja para la edición Puebla de B-Library."""

from functools import lru_cache

from PySide6.QtGui import QColor, qGray

COLORS = {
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
QLabel#title {font:bold 31pt 'Segoe UI';color:#f3f9ff;}
QTabBar::tab:selected {background:#142d49;color:#f3f9ff;border-bottom-color:#6cc4ff;}
QPushButton#studioTab:checked,QPushButton#pdfTab:checked,QPushButton#converterTab:checked {
    background:#1c4d7a;border-color:#86cef9;color:#f1f9ff;
}
QPushButton#primary:disabled {background:#182637;color:#94acc1;border-color:#3d566d;}
"""
