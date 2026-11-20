"""Black and graphite surfaces for the prism edition."""

from functools import lru_cache

from PySide6.QtGui import QColor, qGray


# Give dark surfaces distinct depths and keep reading-status indicators recognizable.
TONES = {
    "#10151c": "#000000",  # window
    "#090d12": "#000000",  # page surround
    "#191f28": "#090909",  # toolbar
    "#1a2029": "#0d0d0d",  # panels
    "#151b23": "#101010",  # text fields and lists
    "#1d242d": "#181818",  # alternate rows
    "#252d37": "#202020",  # controls
    "#242830": "#222222",  # active tab
    "#ebad76": "#dedede",  # primary action
    "#ffca91": "#f5f5f5",  # hover and focus
    "#ffd05c": "#ffd05c",  # favorite
    "#90d8c2": "#90d8c2",  # read
}


@lru_cache(maxsize=None)
def color(original):
    if original in TONES:
        return TONES[original]
    gray = qGray(QColor(original).rgb())
    return QColor(gray, gray, gray).name()


STYLE = """
QLabel#title {font:italic bold 31pt Georgia;color:#f3f3f3;}
QTabBar::tab:selected {background:#191919;border-bottom:3px solid #dedede;}
QPushButton#primary:disabled {color:#929292;background:#222;border-color:#383838;}
QLabel#emptySleeve {background-color:#080808;background-image:url("@grooves@");background-repeat:no-repeat;background-position:bottom right;border:1px solid #282828;border-radius:9px;color:#ccc;}
"""
