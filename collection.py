from pathlib import Path
import sqlite3
from math import cos, sin, pi

from PySide6.QtCore import (
    QEvent,
    QFile,
    QModelIndex,
    QItemSelection,
    QItemSelectionModel,
    QPersistentModelIndex,
    QPointF,
    QRectF,
    QVariantAnimation,
    QEasingCurve,
    Qt,
    QRect,
    QSize,
    QSettings,
    QSignalBlocker,
    QThread,
    Signal,
    QTimer,
)
from PySide6.QtGui import (
    QStandardItemModel,
    QStandardItem,
    QColor,
    QFont,
    QShortcut,
    QPainter,
    QPainterPath,
    QPen,
    QTextLayout,
    QTextOption,
)
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QPushButton,
    QComboBox,
    QCheckBox,
    QGridLayout,
    QLabel,
    QTreeWidget,
    QTreeWidgetItem,
    QHeaderView,
    QTreeView,
    QListView,
    QStackedWidget,
    QSplitter,
    QAbstractItemView,
    QFileDialog,
    QInputDialog,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QMenu,
    QDialog,
    QDialogButtonBox,
    QPlainTextEdit,
    QProgressDialog,
    QStyle,
    QStyledItemDelegate,
    QSizePolicy,
    QStyleOptionViewItem,
    QToolTip,
)

from theme import is_floyd, theme_color, ButtonGlyph, SearchField, glyph
from archives import ARCHIVE_FORMATS, extract_archive
from portable_profile import portable_root
from smart_collections import Rules, SmartCollectionDialog
from bibliography_dialog import BibliographyDialog
from folder_settings import includes_contents
from catalog import (
    BIB_FIELDS,
    FILE_FILTER,
    CATALOG_FORMATS,
    Catalog,
    STATES,
    completion_text,
    folder_name,
    matches_title,
    search_terms,
    volume_key,
)
from listing_export import ListingDialog, collection_records
from library_backup import export_library, read_backup, match_locations, restore_library

VIEWS = ("Lista", "Detalles", "Íconos grandes", "Íconos medianos", "Íconos pequeños")
DETAIL_COLUMNS = {
    "title": BIB_FIELDS["title"],
    "format": "Formato",
    "location": "Ubicación en Windows",
    "read_state": "Estado de lectura",
    **BIB_FIELDS,
    "page": "Leído hasta la página",
    "completed_at": "Fecha de finalización",
}
EXTRA_FIELDS = tuple(key for key in BIB_FIELDS if key != "title")
PAGE_COLUMN = list(DETAIL_COLUMNS).index("page")
COMPLETION_COLUMN = list(DETAIL_COLUMNS).index("completed_at")
SHELF_COMPLETION = Qt.UserRole + 1
HIDDEN_COLUMNS_KEY = "details/hiddenColumns"
EXPANDED_FOLDERS_KEY = "catalog/expandedFolders"


def page_text(state, index):
    return str(index + 1) if state and index is not None else "Sin registrar"


CARD_SIZES = (QSize(178, 262), QSize(138, 189), QSize(110, 148))
COVER_READY = Qt.UserRole + 3
LAST_PAGE = Qt.UserRole + 4
FAVORITE = Qt.UserRole + 5
MISSING = Qt.UserRole + 6
FORMAT_LABEL = Qt.UserRole + 7
STATE_LABEL = Qt.UserRole + 8


class CoverView(QListView):
    resized = Signal()

    def __init__(self):
        super().__init__()
        self.preferred_grid = QSize()

    def fit_grid(self):
        grid = QSize(self.preferred_grid)
        if grid.isValid() and self.viewport().height() > 0:
            grid.setHeight(min(grid.height(), max(128, self.viewport().height() - 8)))
        if self.gridSize() != grid:
            self.setGridSize(grid)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_grid()
        self.resized.emit()


class CoverDelegate(QStyledItemDelegate):
    toggle_requested = Signal(QModelIndex)
    read_requested = Signal(QModelIndex)
    settled = Signal(QModelIndex)

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.pressed = None
        self.animations = {}
        view.viewport().installEventFilter(self)

    def cards(self):
        return isinstance(self.view, QListView) and self.view.viewMode() == QListView.IconMode

    def star_rect(self, rect):
        if self.cards():
            card = rect.adjusted(5, 5, -5, -5)
            compact = card.height() < 152
            side = 22 if compact else 30
            right = (
                card.left() + 5 + card.width() // 3
                if compact and card.width() >= 150
                else card.right() - 5
            )
            return QRect(right - side, card.top() + 4, side, side)
        side = min(24, (rect.height() - 4) // 2)
        return QRect(rect.right() - side - 3, rect.center().y() - side, side, side)

    def read_rect(self, rect):
        star = self.star_rect(rect)
        return star.translated(0, star.height() + 2)

    @staticmethod
    def is_read(index):
        return index.data(STATE_LABEL) == STATES[2]

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind not in (
            QEvent.MouseButtonPress,
            QEvent.MouseButtonDblClick,
            QEvent.MouseButtonRelease,
            QEvent.MouseMove,
            QEvent.ToolTip,
        ):
            return False
        point = event.pos() if kind == QEvent.ToolTip else event.position().toPoint()
        index = self.view.indexAt(point)
        control = None
        if self.view.selectionMode() == QAbstractItemView.MultiSelection:
            return False
        if kind != QEvent.ToolTip and event.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier):
            return False
        if index.isValid() and index.column() == 0:
            rect = self.view.visualRect(index)
            if self.star_rect(rect).contains(point):
                control = "favorite"
            elif self.read_rect(rect).contains(point):
                control = "read"
        hit = control is not None
        if kind == QEvent.ToolTip:
            if control == "favorite":
                text = "Quitar de Favoritos" if index.data(FAVORITE) else "Añadir a Favoritos"
                QToolTip.showText(event.globalPos(), text, obj, self.star_rect(rect))
            elif control == "read":
                text = (
                    "Marcar como no leído (volver a la primera página)"
                    if self.is_read(index)
                    else "Marcar como leído"
                )
                QToolTip.showText(event.globalPos(), text, obj, self.read_rect(rect))
            return hit
        if kind == QEvent.MouseMove:
            obj.setCursor(Qt.PointingHandCursor if hit else Qt.ArrowCursor)
            return self.pressed is not None
        if event.button() != Qt.LeftButton:
            return False
        if kind in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick):
            self.pressed = (QPersistentModelIndex(index), control) if hit else None
            return hit
        if self.pressed is not None:
            pressed, self.pressed = self.pressed, None
            if hit and pressed == (index, control):
                signal = self.read_requested if control == "read" else self.toggle_requested
                signal.emit(index)
            return True
        return False

    def animate(self, index, enabled):
        key = QPersistentModelIndex(index)
        previous = self.animations.pop(key, None)
        start = float(not enabled)
        if previous:
            start = previous.currentValue()
            previous.stop()
            previous.deleteLater()
        animation = QVariantAnimation(self)
        self.animations[key] = animation
        animation.setDuration(240)
        animation.setStartValue(start)
        animation.setEndValue(float(enabled))
        animation.setEasingCurve(QEasingCurve.InOutCubic)
        animation.valueChanged.connect(
            lambda _: self.view.update(QModelIndex(key)) if key.isValid() else None
        )

        def finish():
            self.animations.pop(key, None)
            animation.deleteLater()
            if key.isValid():
                self.settled.emit(QModelIndex(key))

        animation.finished.connect(finish)
        animation.start()

    def paint_star(self, painter, rect, index):
        area = self.star_rect(rect)
        animation = self.animations.get(QPersistentModelIndex(index))
        amount = animation.currentValue() if animation else float(bool(index.data(FAVORITE)))
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        center = QRectF(area).center()
        painter.translate(center)
        radius = area.width() * 0.47
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(17, 22, 29, 228))
        painter.drawEllipse(QPointF(), radius, radius)
        size = radius * (0.67 + 0.08 * sin(pi * amount))
        star = QPainterPath()
        for i in range(10):
            angle = (i / 5 - 0.5) * pi
            r = size if i % 2 == 0 else size * 0.46
            point = QPointF(cos(angle) * r, sin(angle) * r)
            if i == 0:
                star.moveTo(point)
            else:
                star.lineTo(point)
        star.closeSubpath()
        gold = QColor("#ffd34e")
        if amount > 0:
            painter.save()
            painter.setClipRect(
                QRectF(-size, size - 2 * size * amount, 2 * size, 2 * size * amount)
            )
            painter.fillPath(star, gold)
            painter.restore()
        painter.setPen(
            QPen(
                gold if amount else QColor("#e2d9c8"), 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin
            )
        )
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(star)
        painter.restore()

    def paint_controls(self, painter, rect, index):
        self.paint_star(painter, rect, index)
        area = self.read_rect(rect)
        checked = self.is_read(index)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#90d8c2") if checked else QColor(17, 22, 29, 228))
        painter.drawEllipse(QRectF(area).adjusted(1, 1, -1, -1))
        inset = max(3, area.width() // 6)
        glyph("book-read" if checked else "spread", "ink" if checked else "idle").paint(
            painter, area.adjusted(inset, inset, -inset, -inset)
        )
        painter.restore()

    def sizeHint(self, option, index):
        if self.cards():
            return self.view.gridSize()
        size = super().sizeHint(option, index)
        size.setHeight(max(52, size.height()))
        return size

    def paint(self, painter, option, index):
        if not self.cards():
            text_option = QStyleOptionViewItem(option)
            text_option.rect.adjust(0, 0, -32, 0)
            super().paint(painter, text_option, index)
            self.paint_controls(painter, option.rect, index)
            return
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        card = option.rect.adjusted(5, 5, -5, -5)
        selected = bool(option.state & QStyle.State_Selected)
        hovered = bool(option.state & QStyle.State_MouseOver)
        focused = bool(option.state & QStyle.State_HasFocus)
        border = "#ffca91" if selected or focused else "#939caa" if hovered else "#36404b"
        painter.setPen(QPen(QColor(theme_color(border)), 2 if selected or focused else 1))
        painter.setBrush(QColor(theme_color("#332c29" if selected else "#28303a" if hovered else "#202731")))
        painter.drawRoundedRect(card, 8, 8)
        fm = option.fontMetrics
        text_height = fm.height()
        well = card.adjusted(6, 6, -6, -(4 * text_height + 10))
        side_by_side = card.height() < 152 and card.width() >= 150
        if side_by_side:
            well = QRect(card.left() + 5, card.top() + 5, card.width() // 3, card.height() - 10)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(theme_color("#10151c")))
        painter.drawRoundedRect(well, 5, 5)
        icon = index.data(Qt.DecorationRole)
        if index.data(COVER_READY):
            icon.paint(painter, well.adjusted(2, 2, -2, -2), Qt.AlignCenter)
        else:
            rect = QRect(0, 0, 36, 36)
            rect.moveCenter(well.center())
            icon.paint(painter, rect)
        if selected or self.view.selectionMode() == QAbstractItemView.MultiSelection:
            badge = QRect(well.left() + 3, well.top() + 3, 18, 18)
            painter.save()
            painter.setPen(QPen(QColor(theme_color("#e1d4be")), 1))
            painter.setBrush(QColor(theme_color("#efb278" if selected else "#10151c")))
            painter.drawEllipse(badge)
            if selected:
                glyph("check", "ink").paint(painter, badge.adjusted(2, 2, -2, -2))
            painter.restore()

        self.paint_controls(painter, option.rect, index)
        text_box = card.adjusted(9, 0, -9, 0)
        if side_by_side:
            text_box.setLeft(well.right() + 5)
            text_box.setTop(card.top() + 36)
        else:
            text_box.setTop(well.bottom() + 4)
        title = index.data()
        painter.setFont(option.font)
        painter.setPen(QColor(theme_color("#fff1dc")))
        wrap = QTextOption()
        wrap.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        layout = QTextLayout(title, option.font)
        layout.setTextOption(wrap)
        layout.beginLayout()
        line = layout.createLine()
        if line.isValid():
            line.setLineWidth(text_box.width())
            end = line.textLength()
            for n, part in enumerate((title[:end].rstrip(), title[end:].lstrip())):
                rect = QRect(
                    text_box.left(), text_box.top() + n * text_height, text_box.width(), text_height
                )
                painter.drawText(
                    rect,
                    Qt.AlignLeft | Qt.AlignVCenter,
                    fm.elidedText(part, Qt.ElideRight, rect.width()),
                )
        layout.endLayout()
        meta = index.data(FORMAT_LABEL)
        page = index.data(LAST_PAGE)
        if page is not None:
            meta += f"  ·  Pág. {page + 1}"
        small = QFont(option.font)
        small.setPointSizeF(max(8, small.pointSizeF() - 1))
        painter.setFont(small)
        painter.setPen(QColor(theme_color("#e4b78d" if page is not None else "#b3c0ce")))
        meta_rect = QRect(
            text_box.left(), card.bottom() - 2 * text_height - 4, text_box.width(), text_height
        )
        painter.drawText(
            meta_rect,
            Qt.AlignLeft | Qt.AlignVCenter,
            painter.fontMetrics().elidedText(meta, Qt.ElideRight, meta_rect.width()),
        )
        state = "Archivo ausente" if index.data(MISSING) else index.data(STATE_LABEL)
        painter.setPen(QColor("#c4cbd4"))
        painter.drawText(
            meta_rect.translated(0, text_height), Qt.AlignLeft | Qt.AlignVCenter, state
        )
        painter.restore()


class MoveJob(QThread):
    progress = Signal(int, str)

    def __init__(self, dbpath, shelf, destination, plan, parent, *, paths=None):
        super().__init__(parent)
        self.args = shelf, destination, plan
        self.paths = paths
        self.dbpath = dbpath
        self.error = ""
        self.count = 0

    def report(self, i, src):
        self.count = i
        self.progress.emit(i, str(src or ""))
        if src and self.isInterruptionRequested():
            raise ValueError("Operación detenida entre archivos.")

    def run(self):
        db = sqlite3.connect(self.dbpath)
        try:
            Catalog(db).centralize(*self.args, self.report, paths=self.paths)
        except (OSError, ValueError, sqlite3.Error) as exc:
            self.error = str(exc)
        finally:
            db.close()


class ExtractJob(QThread):
    def __init__(self, source, destination, parent):
        super().__init__(parent)
        self.source = source
        self.destination = destination
        self.output = None
        self.error = ""

    def run(self):
        try:
            self.output = extract_archive(self.source, self.destination)
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__


class FolderTree(QTreeWidget):
    mark_clicked = Signal(str, str, bool)

    def mousePressEvent(self, event):
        index = self.indexAt(event.position().toPoint())
        self.pressed_mark = QPersistentModelIndex()
        if event.button() == Qt.LeftButton and index.column() in (1, 2):
            self.pressed_mark = QPersistentModelIndex(index)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        # The mark columns are actions; pointer motion never navigates the tree.
        if self.indexAt(event.position().toPoint()).column() in (1, 2):
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        pressed = getattr(self, "pressed_mark", QPersistentModelIndex())
        self.pressed_mark = QPersistentModelIndex()
        if event.button() == Qt.LeftButton and pressed.isValid():
            index = self.indexAt(event.position().toPoint())
            if index == pressed:
                shelf = index.siblingAtColumn(0).data(Qt.UserRole)
                mark = "favorite" if index.column() == 1 else "is_read"
                self.mark_clicked.emit(shelf, mark, not index.data(Qt.UserRole))
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if self.indexAt(event.position().toPoint()).column() in (1, 2):
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class Collection(QWidget):
    reading_changed = Signal()
    opened = Signal(str)
    letter_requested = Signal(str)
    pdf_requested = Signal(str)
    changed = Signal()

    def __init__(self, catalog, *, favorites=False, cover_loader=None, defer_load=False):
        super().__init__()
        self.catalog = catalog
        self.job = None
        self.favorites = favorites
        self._batch_preview = False
        self.group = ""
        self.smart_name = ""
        self.smart_rules = {}
        self.displayed_group = None
        self.shelf_nodes = {}
        self.view_key = "favorites/view" if favorites else "catalog/view"
        root = portable_root()
        self.settings = (QSettings(str(root / "Datos" / "ajustes.ini"), QSettings.IniFormat)
                         if root else QSettings("BeatNiz", "B-Library"))
        if not root and not self.settings.contains(self.view_key):
            old_settings = QSettings("BeatNiz", "B-Reader")
            if old_settings.contains(self.view_key):
                self.settings.setValue(self.view_key, old_settings.value(self.view_key))
        self.cover_loader = cover_loader
        self.resident_covers = {}
        self.visible_covers = {}
        layout = QVBoxLayout(self)
        self.recommendation = None
        if not favorites:
            self.next_read = QPushButton()
            self.next_read.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            self.next_read.setIconSize(QSize(32, 42))
            self.next_read.setStyleSheet("text-align:left;padding:3px 10px;")
            self.next_read.setCursor(Qt.PointingHandCursor)
            self.next_read.clicked.connect(lambda: self.opened.emit(self.recommendation[0]))
            layout.addWidget(self.next_read)
            self.reading_changed.connect(self.refresh_next_read)
        layout.setContentsMargins(0, 10, 0, 0)
        layout.setSpacing(10)
        split = QSplitter()
        split.setHandleWidth(10)
        layout.addWidget(split, 1)
        self.folder_panel = folders = QWidget()
        folders.setObjectName("folders")
        sidebar = QVBoxLayout(folders)
        sidebar.setContentsMargins(12, 12, 12, 12)
        heading = QLabel("Carpetas favoritas" if favorites else "Carpetas")
        heading.setObjectName("section")
        sidebar.addWidget(heading)
        self.tree = FolderTree()
        self.tree.mark_clicked.connect(self.mark_folder)
        self.tree.setObjectName("folderTree")
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["Carpeta", "Favorito", "Leído"])
        self.tree.setHeaderHidden(True)
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(24)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        for col in (1, 2):
            header.setSectionResizeMode(col, QHeaderView.Fixed)
            header.resizeSection(col, 26)
        self.tree.setRootIsDecorated(not favorites)
        self.tree.setIndentation(13)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.folder_menu)
        sidebar.addWidget(self.tree, 1)
        self.new_shelf = QPushButton("Nueva carpeta…")
        ButtonGlyph(self.new_shelf, "new-folder")
        self.new_shelf.clicked.connect(self.new_folder)
        self.new_shelf.setVisible(not favorites)
        sidebar.addWidget(self.new_shelf)
        if not favorites:
            smart_label = QLabel("Colecciones inteligentes")
            smart_label.setObjectName("section")
            sidebar.addWidget(smart_label)
            smart_bar = QHBoxLayout()
            sidebar.addLayout(smart_bar)
            self.smart_picker = QComboBox()
            self.smart_picker.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            self.smart_picker.setAccessibleName("Abrir colección inteligente")
            self.smart_picker.currentIndexChanged.connect(self.select_smart)
            smart_bar.addWidget(self.smart_picker, 1)
            manage = QPushButton("⋯")
            manage.setAccessibleName("Gestionar colecciones inteligentes")
            manage.setToolTip(manage.accessibleName())
            manage.setFixedWidth(38)
            smart_bar.addWidget(manage)
            menu = QMenu(manage)
            menu.addAction("Nueva colección inteligente…", lambda: self.edit_smart(""))
            self.edit_smart_action = menu.addAction("Editar colección…", lambda: self.edit_smart(self.smart_name))
            self.remove_smart_action = menu.addAction("Eliminar colección…", self.delete_smart)
            manage.setMenu(menu)
        split.addWidget(folders)
        folders.setVisible(not favorites)
        shelf = QWidget()
        content = QVBoxLayout(shelf)
        content.setContentsMargins(0, 0, 0, 0)
        split.addWidget(shelf)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setSizes([198, 800])
        bar = QHBoxLayout()
        content.addLayout(bar)
        self.heading = QLabel()
        self.heading.setObjectName("section")
        self.heading.setMinimumWidth(25)
        self.heading.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        bar.addWidget(self.heading, 1)
        self.refresh_folder_button = QPushButton("Recargar carpeta")
        ButtonGlyph(self.refresh_folder_button, "refresh")
        self.refresh_folder_button.setToolTip("Buscar nuevos libros y archivos comprimidos (F5)")
        self.refresh_folder_button.setVisible(not favorites)
        self.refresh_folder_button.clicked.connect(self.refresh_folder)
        self.refresh_folder_shortcut = QShortcut("F5", self, context=Qt.WidgetWithChildrenShortcut)
        self.refresh_folder_shortcut.activated.connect(self.refresh_folder)
        bar.addWidget(self.refresh_folder_button)
        self.view = QComboBox()
        self.view.setAccessibleName("Vista de la colección")
        for name, symbol in zip(VIEWS, ("list", "details", "grid", "grid", "grid")):
            self.view.addItem(glyph(symbol), name)
        self.view.setCurrentText(self.settings.value(self.view_key, "Íconos grandes"))
        self.columns_button = QPushButton("Columnas…")
        ButtonGlyph(self.columns_button, "details")
        self.columns_button.setToolTip("Elegir los datos visibles en Detalles")
        self.columns_button.clicked.connect(self.choose_columns)
        bar.addWidget(self.columns_button)
        bar.addWidget(self.view)
        self.folder_completion = QLabel()
        self.folder_completion.setObjectName("caption")
        content.addWidget(self.folder_completion)
        filters = QHBoxLayout()
        content.addLayout(filters)
        self.title_query = SearchField("Buscar título…")
        filters.addWidget(self.title_query, 1)
        self.format_filter = QComboBox()
        self.format_filter.addItems(["Formato", *(ext[1:].upper() for ext in sorted(CATALOG_FORMATS))])
        self.format_filter.setAccessibleName("Filtrar por formato")
        filters.addWidget(self.format_filter)
        self.state_filter = QComboBox()
        self.state_filter.addItems(["Estado", *STATES])
        self.state_filter.setAccessibleName("Filtrar por estado de lectura")
        filters.addWidget(self.state_filter)
        self.only_favorites = QPushButton("★")
        self.only_favorites.setCheckable(True)
        self.only_favorites.setAccessibleName("Solo favoritos")
        self.only_favorites.setToolTip("Mostrar solo favoritos")
        filters.addWidget(self.only_favorites)
        self.only_favorites.setVisible(not favorites)
        self.stack = QStackedWidget()
        content.addWidget(self.stack, 1)
        self.details = QTreeView()
        self.details.setRootIsDecorated(False)
        self.icons = CoverView()
        self.icons.setMouseTracking(True)
        self.details.setMouseTracking(True)
        for view in (self.icons, self.details):
            delegate = CoverDelegate(view)
            view.setItemDelegateForColumn(0, delegate)
            delegate.toggle_requested.connect(lambda index, d=delegate: self.toggle_star(index, d))
            delegate.read_requested.connect(self.toggle_read)
            delegate.settled.connect(self.favorite_settled)
        self.icons.setResizeMode(QListView.Adjust)
        self.icons.setMovement(QListView.Static)
        self.icons.setWordWrap(True)
        self.model = QStandardItemModel(self)
        self.model.setHorizontalHeaderLabels(list(DETAIL_COLUMNS.values()))
        self.details_loaded = False
        for widget in (self.details, self.icons):
            widget.setModel(self.model)
            widget.setEditTriggers(QAbstractItemView.NoEditTriggers)
            widget.setSelectionMode(QAbstractItemView.ExtendedSelection)
            widget.setContextMenuPolicy(Qt.CustomContextMenu)
            widget.customContextMenuRequested.connect(
                lambda point, view=widget: self.file_menu(view, point)
            )
            widget.activated.connect(self.activate_file)
            self.stack.addWidget(widget)
        header = self.details.header()
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(65)
        header.moveSection(header.visualIndex(2), header.count() - 1)
        header.moveSection(header.visualIndex(COMPLETION_COLUMN), header.visualIndex(3) + 1)
        self.details.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        widths = {"title": 235, "format": 80, "location": 260, "notes": 300}
        for column, (key, label) in enumerate(DETAIL_COLUMNS.items()):
            width = max(header.fontMetrics().horizontalAdvance(label) + 30, widths.get(key, 150))
            self.details.setColumnWidth(column, width)
        self.empty = QLabel()
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.setObjectName("emptySleeve" if is_floyd() else "caption")
        self.stack.addWidget(self.empty)
        self.status = QLabel()
        self.status.setObjectName("caption")
        footer = QHBoxLayout()
        footer.addWidget(self.status, 1)
        self.multi_select = QPushButton("Seleccionar")
        self.multi_select.setCheckable(True)
        self.multi_select.setToolTip("Seleccionar varios títulos con un clic en cada uno")
        self.multi_select.toggled.connect(self.set_multi_select)
        footer.addWidget(self.multi_select)
        self.select_all = QPushButton("Seleccionar todo")
        self.select_all.clicked.connect(self.toggle_select_all)
        footer.addWidget(self.select_all)
        self.batch_mark = QPushButton("Marcar como…")
        marks = QMenu(self.batch_mark)
        marks.addAction(glyph("favorite"), "Añadir a Favoritos", lambda: self.apply_marks(favorite=True))
        marks.addAction("Quitar de Favoritos", lambda: self.apply_marks(favorite=False))
        marks.addSeparator()
        for state, title in enumerate(("Sin empezar (reiniciar página)", "En lectura", "Leído / terminado")):
            marks.addAction(title, lambda checked=False, value=state: self.apply_marks(state=value))
        self.batch_mark.setMenu(marks)
        self.batch_manage = QPushButton("Gestionar selección")
        management = QMenu(self.batch_manage)
        management.aboutToShow.connect(self.prepare_batch_management)
        self.batch_manage.setMenu(management)
        self.batch_tools = QWidget()
        tools = QHBoxLayout(self.batch_tools)
        tools.setContentsMargins(0, 0, 0, 0)
        tools.addStretch()
        tools.addWidget(self.batch_mark)
        tools.addWidget(self.batch_manage)
        content.addLayout(footer)
        content.addWidget(self.batch_tools)
        for view in (self.icons, self.details):
            view.selectionModel().selectionChanged.connect(self.update_selection_bar)
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(self.load_cover)
        self.icons.verticalScrollBar().valueChanged.connect(lambda: self.timer.start(50))
        self.icons.resized.connect(lambda: self.timer.start(50))
        self.view.currentIndexChanged.connect(self.set_view)
        self.title_query.textChanged.connect(self.reload_files)
        self.format_filter.currentIndexChanged.connect(self.reload_files)
        self.state_filter.currentIndexChanged.connect(self.reload_files)
        self.only_favorites.toggled.connect(self.reload_files)
        self.tree.currentItemChanged.connect(self.selected_folder)
        if not favorites:
            self.tree.itemExpanded.connect(lambda item: self.save_expansion(item, True))
            self.tree.itemCollapsed.connect(lambda item: self.save_expansion(item, False))
        if not favorites and not defer_load:
            self.reload()

    def menu(self, parent):
        menu = QMenu(parent)
        menu.addAction("Importar archivos…", self.import_files)
        menu.addAction("Importar carpeta…", self.import_folder)
        menu.addSeparator()
        menu.addAction("Centralizar en…", self.centralize)
        menu.addSeparator()
        menu.addAction("Exportar listado…", self.export_listing)
        menu.addAction("Guardar copia de seguridad…", self.export_backup)
        menu.addAction("Restaurar copia de seguridad…", self.restore_backup)
        return menu

    def export_listing(self):
        try:
            dialog = ListingDialog(collection_records(self.catalog.db), self)
        except sqlite3.Error as exc:
            QMessageBox.warning(self, "No se pudo leer la colección", str(exc))
            return
        if dialog.exec() == QDialog.Accepted:
            self.status.setText("Listado exportado.")
        dialog.deleteLater()

    def export_backup(self):
        dest, _ = QFileDialog.getSaveFileName(
            self, "Guardar copia de seguridad", "B-Library.blibrary", "Biblioteca (*.blibrary)"
        )
        if dest:
            try:
                export_library(self.catalog.db, dest)
                self.status.setText("Copia guardada.")
            except (OSError, ValueError, sqlite3.Error) as exc:
                QMessageBox.warning(self, "Copia de seguridad", str(exc))

    def restore_backup(self):
        src, _ = QFileDialog.getOpenFileName(
            self, "Restaurar biblioteca", "", "Biblioteca (*.blibrary)"
        )
        if not src:
            return
        try:
            tables = read_backup(src)
            missing = sum(not Path(row[0]).is_file() for row in tables["library_files"])
            locations = {}
            if missing:
                root = QFileDialog.getExistingDirectory(
                    self, "Buscar los libros en otra carpeta (Cancelar para conservar sus rutas)"
                )
                if root:
                    locations = match_locations(tables, root)
            box = QMessageBox(self)
            box.setWindowTitle("Restaurar biblioteca")
            box.setText(
                f"¿Reemplazar la biblioteca actual con los {len(tables['library_files'])} títulos de esta copia?"
            )
            box.setInformativeText(
                f"Archivos ausentes en su ruta original: {missing}. Las coincidencias únicas se vinculan por nombre. Los libros de Windows se conservan."
            )
            if locations:
                box.setDetailedText("\n".join(f"{old} → {new}" for old, new in locations.items()))
            accept = box.addButton("Restaurar", QMessageBox.AcceptRole)
            box.setDefaultButton(box.addButton("Cancelar", QMessageBox.RejectRole))
            box.exec()
            if box.clickedButton() is not accept:
                return
            restore_library(self.catalog.db, tables, locations)
            self.group = ""
            self.changed.emit()
            self.status.setText("Biblioteca restaurada.")
        except (OSError, ValueError, sqlite3.Error, RecursionError) as exc:
            QMessageBox.warning(self, "No se pudo restaurar la copia", str(exc))

    def load_smart_picker(self):
        self.smart_rules = {
            name: Rules(*values) for name, *values in self.catalog.db.execute(
                "SELECT name,query,work_type,format,state,favorite,series_title,authors,publisher FROM smart_collections ORDER BY name COLLATE NOCASE"
            )
        }
        if self.group or self.smart_name not in self.smart_rules:
            self.smart_name = ""
        with QSignalBlocker(self.smart_picker):
            self.smart_picker.clear()
            self.smart_picker.addItem("Elegir colección…", "")
            for name in self.smart_rules:
                self.smart_picker.addItem(name, name)
            self.smart_picker.setCurrentIndex(self.smart_picker.findData(self.smart_name))
        self.update_smart_actions()

    def update_smart_actions(self):
        self.edit_smart_action.setEnabled(bool(self.smart_name))
        self.remove_smart_action.setEnabled(bool(self.smart_name))
        self.smart_picker.setToolTip(self.smart_rules[self.smart_name].description() if self.smart_name
                                     else "Elige una búsqueda guardada de toda la biblioteca.")

    def select_smart(self):
        self.open_smart(self.smart_picker.currentData() or "")

    def open_smart(self, name):
        self.smart_name = name
        self.group = ""
        with (QSignalBlocker(self.title_query), QSignalBlocker(self.format_filter),
              QSignalBlocker(self.state_filter), QSignalBlocker(self.only_favorites)):
            self.title_query.clear()
            self.format_filter.setCurrentIndex(0)
            self.state_filter.setCurrentIndex(0)
            self.only_favorites.setChecked(False)
        self.reload()

    def edit_smart(self, existing):
        rules = self.smart_rules.get(existing) or Rules(
            query=self.title_query.text().strip(),
            format=("." + self.format_filter.currentText().lower()) if self.format_filter.currentIndex() else "",
            state=self.state_filter.currentIndex() - 1, favorite=self.only_favorites.isChecked(),
        )
        dialog = SmartCollectionDialog(self, existing, rules, self.smart_rules)
        if dialog.exec() != QDialog.Accepted:
            return
        name = dialog.name.text().strip()
        try:
            with self.catalog.db:
                if existing:
                    self.catalog.db.execute(
                        "UPDATE smart_collections SET name=?,query=?,work_type=?,format=?,state=?,favorite=?,series_title=?,authors=?,publisher=? WHERE name=?",
                        (name, *dialog.rules(), existing),
                    )
                else:
                    self.catalog.db.execute("INSERT INTO smart_collections VALUES(?,?,?,?,?,?,?,?,?)", (name, *dialog.rules()))
        except sqlite3.Error as exc:
            QMessageBox.warning(self, "Colección inteligente", str(exc))
            return
        self.open_smart(name)

    def delete_smart(self):
        if self.smart_name and QMessageBox.question(
            self, "Eliminar colección inteligente",
            f"¿Eliminar «{self.smart_name}»? Los títulos seguirán en tu biblioteca.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) == QMessageBox.Yes:
            with self.catalog.db:
                self.catalog.db.execute("DELETE FROM smart_collections WHERE name=?", (self.smart_name,))
            self.open_smart("")

    def expanded_folders(self):
        return set(self.settings.value(EXPANDED_FOLDERS_KEY, [""], type=list))

    def save_expansion(self, item, expanded):
        folders = self.expanded_folders()
        shelf = item.data(0, Qt.UserRole)
        folders.add(shelf) if expanded else folders.discard(shelf)
        self.settings.setValue(EXPANDED_FOLDERS_KEY, sorted(folders))

    def reload(self):
        if not self.favorites:
            self.load_smart_picker()
        expanded = self.expanded_folders() if not self.favorites else set()
        entries = self.catalog.shelf_entries(self.favorites, with_completion=True)
        self.folder_panel.setVisible(not self.favorites or bool(entries))
        self.tree.blockSignals(True)
        self.tree.clear()
        root = QTreeWidgetItem(
            self.tree, ["Títulos favoritos" if self.favorites else "Todos los archivos"]
        )
        root.setFirstColumnSpanned(True)
        root.setIcon(0, glyph("library", "active"))
        root.setData(0, Qt.UserRole, "")
        nodes = {"": root}
        for shelf, series, favorite, is_read, completed_at in entries:
            parent, _, leaf = shelf.rpartition("/")
            if self.favorites:
                item = QTreeWidgetItem(self.tree, [shelf])
            else:
                item = QTreeWidgetItem(nodes[parent], [leaf])
            item.setIcon(0, glyph("spread" if series else "folder"))
            item.setData(0, Qt.UserRole, shelf)
            if is_read:
                stamp = completion_text(completed_at)
                summary = (
                    f"Carpeta completada el {stamp}"
                    if stamp
                    else "Carpeta completada · Fecha sin registrar"
                )
                item.setData(0, SHELF_COMPLETION, summary)
                item.setToolTip(0, f"{shelf}\n{summary}")
            else:
                item.setToolTip(0, shelf)
            self.add_folder_mark(item, shelf, "favorite", bool(favorite), 1)
            self.add_folder_mark(item, shelf, "is_read", bool(is_read), 2)
            nodes[shelf] = item
        for shelf in expanded.intersection(nodes):
            nodes[shelf].setExpanded(True)
        current = nodes.get(self.group, root)
        if current is not root and self.group != self.displayed_group:
            self.tree.scrollToItem(current)
        self.tree.setCurrentItem(None if self.smart_name else current)
        self.shelf_nodes = nodes
        self.tree.blockSignals(False)
        if self.smart_name:
            self.refresh_folder_button.setEnabled(False)
            self.refresh_folder_shortcut.setEnabled(False)
            self.folder_completion.clear()
            self.reload_files()
        else:
            self.selected_folder(self.tree.currentItem())

        if not self.favorites:
            self.refresh_next_read()

    def refresh_next_read(self):
        entry = self.catalog.next_to_read()
        self.next_read.setVisible(bool(entry))
        if entry == self.recommendation:
            return
        self.recommendation = entry
        if self.cover_loader:
            self.cover_loader.cancel(self.next_read)
        if entry:
            path, title, shelf = entry
            caption = f"Siguiente por leer  ·  {shelf.rpartition('/')[2]}  ·  {title}"
            self.next_read.setText(caption.replace("&", "&&"))
            self.next_read.setAccessibleName(caption)
            self.next_read.setToolTip(f"{caption}\n{path}")
            self.next_read.setIcon(glyph("book"))
            if self.cover_loader:
                self.cover_loader.request(self.next_read, [path], self.next_cover_loaded)

    def next_cover_loaded(self, path, icon, _missing):
        if self.recommendation and self.recommendation[0] == path and not icon.isNull():
            self.next_read.setIcon(icon)

    def add_folder_mark(self, item, shelf, mark, checked, column):
        if mark == "favorite":
            icon = glyph("favorite", "gold" if checked else "idle")
            action = "Quitar de favoritos" if checked else "Marcar como favorita"
        else:
            icon = glyph("book-read", "mint") if checked else glyph("spread")
            action = "Marcar como no leída" if checked else "Marcar como leída"
        item.setIcon(column, icon)
        item.setData(column, Qt.UserRole, checked)
        item.setData(column, Qt.AccessibleTextRole, action)
        item.setToolTip(column, f"{action} · {shelf}")

    def mark_folder(self, shelf, mark, enabled):
        recursive = includes_contents(self.settings, mark)
        try:
            self.catalog.set_shelf_mark(shelf, mark, enabled, recursive=recursive)
        except (ValueError, sqlite3.Error) as exc:
            QMessageBox.warning(self, "Marca de carpeta", str(exc))
        self.reload()
        if recursive and mark == "is_read":
            self.reading_changed.emit()

    def selected_folder(self, item, *_):
        if item is None:
            return
        if self.smart_name:
            self.smart_name = ""
            with QSignalBlocker(self.smart_picker):
                self.smart_picker.setCurrentIndex(0)
            self.update_smart_actions()
        self.group = item.data(0, Qt.UserRole) or ""
        can_refresh = bool(self.group) and not self.favorites
        self.refresh_folder_button.setEnabled(can_refresh)
        self.refresh_folder_shortcut.setEnabled(can_refresh)
        self.folder_completion.setText(item.data(0, SHELF_COMPLETION) or "")
        self.reload_files()

    def reload_files(self):
        self.resident_covers.clear()
        self.model.removeRows(0, self.model.rowCount())
        self.details_loaded = self.view.currentIndex() == 1
        extra_sql = "".join(f",f.{key}" for key in EXTRA_FIELDS) if self.details_loaded else ""
        query = self.title_query.text().strip()
        terms = search_terms(query)
        fmt = self.format_filter.currentText().lower() if self.format_filter.currentIndex() else ""
        state = self.state_filter.currentIndex() - 1
        only_fav = (self.favorites and not self.group) or self.only_favorites.isChecked()
        rules = self.smart_rules.get(self.smart_name, Rules())
        smart_terms = search_terms(rules.query)
        bib_filters = {key: getattr(rules, key) for key in ("series_title", "authors", "publisher")
                       if getattr(rules, key)}
        conditions = "".join(f" AND matches_field(f.{key},?)" for key in bib_filters)
        records = self.catalog.db.execute(
            f"SELECT f.path,f.favorite,f.read_state,f.volume_order,r.page,f.title,f.completed_at{extra_sql} FROM library_files f "
            "LEFT JOIN recent r ON f.path=r.path WHERE (?='' OR f.shelf=? OR (? AND instr(f.shelf, ? || '/')=1)) "
            "AND (?=-1 OR f.read_state=?) AND (?=0 OR f.favorite=1) "
            "AND (?='' OR f.work_type=?) AND (?=-1 OR f.read_state=?)" + conditions,
            (self.group, self.group, self.favorites, self.group, state, state, only_fav or rules.favorite,
             rules.work_type, rules.work_type, rules.state, rules.state, *bib_filters.values()),
        )
        series = self.group in self.catalog.series()
        rows = [
            r
            for r in records
            if (not fmt or Path(r[0]).suffix.lower() == "." + fmt)
            and (not rules.format or Path(r[0]).suffix.lower() == rules.format)
            and (not smart_terms or matches_title(f"{r[5]} {Path(r[0]).stem}", smart_terms))
            and (not query or matches_title(f"{r[5]} {Path(r[0]).stem}", terms))
        ]
        rows.sort(key=lambda r: volume_key((r[0], r[3] if series else None), r[5]))
        icon = glyph("book")
        archive_icon = glyph("archive")
        gallery = []
        for filename, favorite, read_state, _, page, title, completed_at, *metadata in rows:
            path = Path(filename)
            archive = path.suffix.lower() in ARCHIVE_FORMATS
            name = QStandardItem(archive_icon if archive else icon, title or path.stem)
            if archive:
                name.setData(True, Qt.UserRole + 2)
            name.setData(str(path))
            name.setData(bool(favorite), FAVORITE)
            name.setToolTip(str(path))
            name.setData(page, LAST_PAGE)
            name.setData(STATES[read_state], STATE_LABEL)
            name.setData(path.suffix[1:].upper(), FORMAT_LABEL)
            if not self.details_loaded:
                gallery.append(name)
                continue
            items = [
                name,
                QStandardItem(path.suffix[1:].upper()),
                QStandardItem(str(path.parent)),
                QStandardItem(STATES[read_state]),
            ]
            if self.details_loaded:
                for value in metadata:
                    cell = QStandardItem(" ".join(value.splitlines()) or "—")
                    cell.setToolTip(value)
                    items.append(cell)
                items.append(QStandardItem(page_text(read_state, page)))
                items.append(
                    QStandardItem(
                        completion_text(completed_at)
                        or ("Sin registrar" if read_state == 2 else "")
                    )
                )
            self.model.appendRow(items)
        if gallery:
            self.model.invisibleRootItem().appendRows(gallery)
        self.heading.setText(
            self.smart_name or self.group.rpartition("/")[2]
            or ("Favoritos" if self.favorites else "Todos los archivos")
        )
        self.heading.setToolTip(rules.description() if self.smart_name else self.group or self.heading.text())
        self.empty.setText(
            "No hay títulos con estos filtros."
            if self.smart_name or query or fmt or state >= 0 or self.only_favorites.isChecked()
            else (
                "Esta carpeta está vacía."
                if self.group and self.favorites
                else (
                    "Marca la estrella de un título o una carpeta en Mi colección para guardarlo aquí."
                    if self.favorites
                    else "Importa archivos o una carpeta para añadir títulos aquí."
                )
            )
        )
        self.apply_view()
        view_key = ("smart", self.smart_name) if self.smart_name else self.group
        if self.displayed_group != view_key:
            self.icons.scrollToTop()
            self.details.scrollToTop()
            self.displayed_group = view_key

    def choose_columns(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Columnas de la vista Detalles")
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("Selecciona los datos que quieres ver en cada fila."))
        grid = QGridLayout()
        layout.addLayout(grid)
        checks = []
        for i in range(self.details.header().count()):
            column = self.details.header().logicalIndex(i)
            label = self.model.headerData(column, Qt.Horizontal)
            check = QCheckBox(label)
            check.setChecked(not self.details.isColumnHidden(column))
            grid.addWidget(check, i // 2, i % 2)
            checks.append((column, check))
        buttons = QDialogButtonBox()
        show_all = buttons.addButton("Mostrar todo", QDialogButtonBox.ResetRole)

        def check_all():
            for _, check in checks:
                check.setChecked(True)

        show_all.clicked.connect(check_all)
        apply = buttons.addButton("Aplicar", QDialogButtonBox.AcceptRole)
        apply.setObjectName("primary")
        buttons.addButton("Cancelar", QDialogButtonBox.RejectRole)

        def update_apply():
            apply.setEnabled(any(check.isChecked() for _, check in checks))

        for _, check in checks:
            check.toggled.connect(update_apply)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() == QDialog.Accepted:
            keys = list(DETAIL_COLUMNS)
            hidden = [keys[col] for col, check in checks if not check.isChecked()]
            self.settings.setValue(HIDDEN_COLUMNS_KEY, hidden)
            self.apply_columns()
        dialog.deleteLater()

    def apply_columns(self):
        hidden = self.settings.value(HIDDEN_COLUMNS_KEY, [], type=list)
        if all(key in hidden for key in DETAIL_COLUMNS):
            hidden = []
        for column, key in enumerate(DETAIL_COLUMNS):
            self.details.setColumnHidden(column, key in hidden)
        self.folder_completion.setVisible(
            bool(self.folder_completion.text()) and "completed_at" not in hidden
        )

    def set_view(self, *_):
        paths = self.selected()
        if self.view.currentIndex() == 1 and not self.details_loaded:
            self.reload_files()
        else:
            self.apply_view()
        self.restore_selection(paths)

    def apply_view(self):
        index = self.view.currentIndex()
        self.columns_button.setVisible(index == 1)
        if index == 1:
            self.apply_columns()
        else:
            self.folder_completion.hide()
        self.settings.setValue(self.view_key, self.view.currentText())
        self.stack.setCurrentWidget(
            (self.details if index == 1 else self.icons) if self.model.rowCount() else self.empty
        )
        self.icons.setViewMode(QListView.IconMode if index >= 2 else QListView.ListMode)
        self.icons.setMovement(QListView.Static)
        self.icons.setIconSize(QSize(20, 20))
        self.icons.preferred_grid = CARD_SIZES[index - 2] if index >= 2 else QSize()
        self.icons.fit_grid()
        self.update_selection_bar()
        self.timer.start(20)

    def load_cover(self):
        if not self.cover_loader:
            return
        if self.view.currentIndex() < 2 or not self.icons.isVisible():
            self.cover_loader.cancel(self)
            return
        area = self.icons.viewport().rect()
        # Icon rows run left to right, in ascending vertical order.
        # Find the first visible grid line without walking the whole catalog.
        low, high = 0, self.model.rowCount()
        while low < high:
            middle = (low + high) // 2
            rect = self.icons.visualRect(self.model.index(middle, 0))
            if rect.bottom() < area.top():
                low = middle + 1
            else:
                high = middle
        self.visible_covers = {}
        for row in range(low, self.model.rowCount()):
            index = self.model.index(row, 0)
            rect = self.icons.visualRect(index)
            if rect.top() > area.bottom():
                break
            if rect.intersects(area) and not index.data(COVER_READY):
                self.visible_covers[index.data(Qt.UserRole + 1)] = QPersistentModelIndex(index)
        self.cover_loader.request(self, self.visible_covers, self.cover_loaded)

    def cover_loaded(self, path, icon, missing):
        index = self.visible_covers.get(path)
        if index is None or not index.isValid():
            return
        item = self.model.item(index.row())
        item.setData(True, Qt.UserRole + 2)
        if not icon.isNull():
            item.setIcon(icon)
            item.setData(True, COVER_READY)
            self.resident_covers[path] = index
            if len(self.resident_covers) > 96:
                old = next(iter(self.resident_covers))
                previous = self.resident_covers.pop(old)
                if previous.isValid():
                    old_item = self.model.item(previous.row())
                    old_item.setIcon(glyph("book"))
                    old_item.setData(False, COVER_READY)
        elif missing:
            item.setData(True, MISSING)
            item.setToolTip(f"{path}\\nClic derecho → Localizar archivo…")

    def hideEvent(self, event):
        if self.cover_loader:
            self.cover_loader.cancel(self)
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        self.timer.start(50)

    def activate_file(self, index):
        if not self.multi_select.isChecked():
            self.opened.emit(self.model.item(index.row(), 0).data())

    def selected_rows(self):
        view = self.stack.currentWidget()
        if view not in (self.icons, self.details):
            return set()
        return {row for span in view.selectionModel().selection()
                for row in range(span.top(), span.bottom() + 1)}

    def selected(self):
        return [self.model.item(row).data() for row in sorted(self.selected_rows())]

    def restore_selection(self, paths):
        view = self.stack.currentWidget()
        if view not in (self.icons, self.details):
            return
        wanted = set(paths)
        selection = QItemSelection()
        if wanted:
            first = None
            for row in range(self.model.rowCount() + 1):
                included = row < self.model.rowCount() and self.model.item(row).data() in wanted
                if included and first is None:
                    first = row
                elif not included and first is not None:
                    selection.select(self.model.index(first, 0), self.model.index(row - 1, 0))
                    first = None
        view.selectionModel().select(selection, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)

    def set_multi_select(self, enabled):
        mode = QAbstractItemView.MultiSelection if enabled else QAbstractItemView.ExtendedSelection
        for view in (self.icons, self.details):
            view.setSelectionMode(mode)
            view.viewport().unsetCursor()
            if not enabled:
                view.clearSelection()
        self.multi_select.setText("Listo" if enabled else "Seleccionar")
        self.multi_select.setToolTip("Salir de la selección múltiple" if enabled else "Seleccionar varios títulos con un clic en cada uno")
        self.update_selection_bar()

    def toggle_select_all(self):
        view = self.stack.currentWidget()
        if view in (self.icons, self.details):
            if len(self.selected_rows()) == self.model.rowCount():
                view.clearSelection()
            else:
                view.selectAll()

    def preview_selection_tools(self, show):
        if self._batch_preview != show:
            self._batch_preview = show
            self.update_selection_bar()

    def update_selection_bar(self):
        count = len(self.selected_rows())
        total = self.model.rowCount()
        active = self.multi_select.isChecked()
        self.multi_select.setEnabled(active or total > 0)
        self.select_all.setVisible(active or self._batch_preview)
        self.select_all.setText("Quitar selección" if count and count == total else "Seleccionar todo")
        self.select_all.setEnabled(total > 0)
        self.batch_tools.setVisible(active or count > 1 or self._batch_preview)
        self.batch_tools.setEnabled(count > 0)
        if active or count > 1:
            self.status.setText(f"Selección: {count} de {total}")
        else:
            self.status.setText(f"{total} {'título' if total == 1 else 'títulos'}")

    def apply_marks(self, *, favorite=None, state=None):
        paths = self.selected()
        if not paths:
            return
        if favorite is not None:
            self.catalog.set_favorite(paths, favorite)
        else:
            self.catalog.set_state(paths, state)
            self.reading_changed.emit()
        self.reload_files()
        self.restore_selection(paths)

    def file_menu(self, view, point):
        index = view.indexAt(point)
        if not index.isValid():
            return
        if not view.selectionModel().isSelected(index):
            view.setCurrentIndex(index)
        menu = QMenu(self)
        self.fill_actions(menu, self.selected())
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(view.viewport().mapToGlobal(point))

    def fill_actions(self, menu, paths):
        if len(paths) == 1:
            suffix = Path(paths[0]).suffix.lower()
            if suffix in ARCHIVE_FORMATS:
                menu.addAction(glyph("archive"), "Extraer contenido…", lambda: self.opened.emit(paths[0]))
            else:
                menu.addAction(glyph("open"), "Abrir", lambda: self.opened.emit(paths[0]))
                menu.addAction(
                    glyph("edit"), "Abrir en HT…", lambda: self.letter_requested.emit(paths[0])
                )
            if suffix == ".pdf":
                menu.addAction(
                    glyph("details"), "Abrir en PE…", lambda: self.pdf_requested.emit(paths[0])
                )
            menu.addAction(
                glyph("edit"), "Ficha bibliográfica…", lambda: self.edit_bibliography(paths[0])
            )
            menu.addSeparator()
        status = menu.addMenu("Estado de lectura")
        for idx, label in enumerate(STATES):
            status.addAction(label, lambda checked=False, n=idx: self.mark_state(paths, n))
        if len(paths) == 1 and not Path(paths[0]).is_file():
            menu.addAction("Localizar archivo…", lambda: self.locate(paths[0]))
        self.add_management_actions(menu, paths)

    def prepare_batch_management(self):
        menu = self.batch_manage.menu()
        menu.clear()
        self.add_management_actions(menu, self.selected())

    def add_management_actions(self, menu, paths):
        menu.addAction(glyph("folder"), "Agrupar en…", lambda: self.group_files(paths))
        menu.addAction(glyph("transfer"), "Mover en el dispositivo…", lambda: self.centralize(paths=paths))
        menu.addAction(glyph("remove"), "Dejar de gestionar…", lambda: self.forget(paths))
        menu.addSeparator()
        menu.addAction(glyph("delete"), "Borrar del dispositivo…", lambda: self.trash_files(paths))

    def edit_bibliography(self, path):
        if BibliographyDialog(self.catalog, path, self).exec() == QDialog.Accepted:
            self.changed.emit()

    def mark_state(self, paths, state):
        self.catalog.set_state(paths, state)
        self.changed.emit()

    def locate(self, old):
        new, _ = QFileDialog.getOpenFileName(
            self,
            f"Localizar {Path(old).name}",
            "",
            f"Archivo correspondiente (*{Path(old).suffix})",
        )
        if new:
            try:
                new = self.catalog.relink(old, new)
                self.changed.emit()
                return new
            except (OSError, ValueError, sqlite3.Error) as exc:
                QMessageBox.warning(self, "No se pudo vincular el archivo", str(exc))
        return None

    def toggle_star(self, index, delegate):
        enabled = not index.data(FAVORITE)
        self.catalog.set_favorite([self.model.itemFromIndex(index).data()], enabled)
        self.model.setData(index, enabled, FAVORITE)
        delegate.animate(index, enabled)

    def toggle_read(self, index):
        state = 0 if CoverDelegate.is_read(index) else 2
        item = self.model.itemFromIndex(index)
        self.catalog.set_state([item.data()], state)
        if state == 0 and item.data(LAST_PAGE) is not None:
            item.setData(0, LAST_PAGE)
        item.setData(STATES[state], STATE_LABEL)
        if self.details_loaded:
            self.model.setData(index.siblingAtColumn(3), STATES[state])
            stamp = self.catalog.db.execute(
                "SELECT completed_at FROM library_files WHERE path=?", (item.data(),)
            ).fetchone()[0]
            self.model.setData(index.siblingAtColumn(COMPLETION_COLUMN), completion_text(stamp))
            self.model.setData(
                index.siblingAtColumn(PAGE_COLUMN), page_text(state, item.data(LAST_PAGE))
            )
        self.model.dataChanged.emit(index, index)
        if (self.state_filter.currentIndex() not in (0, state + 1)
                or self.smart_rules.get(self.smart_name, Rules()).state not in (-1, state)):
            self.remove_visible_row(index)
        self.reading_changed.emit()

    def favorite_settled(self, index):
        if (
            (self.favorites and not self.group) or self.only_favorites.isChecked()
            or self.smart_rules.get(self.smart_name, Rules()).favorite
        ) and not index.data(FAVORITE):
            self.remove_visible_row(index)

    def remove_visible_row(self, index):
        self.model.removeRow(index.row())
        count = self.model.rowCount()
        if not count:
            self.stack.setCurrentWidget(self.empty)
        self.update_selection_bar()

    def new_folder(self):
        name, ok = QInputDialog.getText(self, "Nueva carpeta virtual", "Nombre de la carpeta")
        if ok:
            try:
                self.group = self.catalog.add_shelf(self.group, name)
            except (ValueError, sqlite3.Error) as exc:
                QMessageBox.warning(self, "No se pudo crear la carpeta", str(exc))
                return
            self.reload()

    def folder_menu(self, point):
        item = self.tree.itemAt(point)
        if item is None or not item.data(0, Qt.UserRole):
            return
        self.tree.setCurrentItem(item)
        old = self.group
        menu = QMenu(self)
        is_series = old in self.catalog.series()
        mark_series = menu.addAction("Tratar como serie")
        mark_series.setCheckable(True)
        mark_series.setChecked(is_series)
        order = menu.addAction("Ordenar tomos…")
        order.setEnabled(is_series)
        menu.addSeparator()
        rename = menu.addAction("Renombrar carpeta…")
        remove = menu.addAction("Eliminar carpeta vacía")
        folders = self.catalog.shelves()
        remove.setEnabled(
            not any(g == old for _, g in self.catalog.files())
            and not any(s.startswith(old + "/") for s in folders)
        )
        action = menu.exec(self.tree.viewport().mapToGlobal(point))
        try:
            if action == mark_series:
                self.catalog.set_series(old, mark_series.isChecked())
            elif action == order:
                self.order_series(old)
            elif action == rename:
                parent, _, leaf = old.rpartition("/")
                name, ok = QInputDialog.getText(
                    self, "Renombrar carpeta virtual", "Nuevo nombre", text=leaf
                )
                if not ok:
                    return
                new = "/".join(filter(None, (parent, folder_name(name))))
                with self.catalog.db:
                    for group in folders:
                        if group == old or group.startswith(old + "/"):
                            target = new + group[len(old) :]
                            self.catalog.db.execute(
                                "UPDATE shelves SET name=? WHERE name=?", (target, group)
                            )
                            self.catalog.db.execute(
                                "UPDATE library_files SET shelf=? WHERE shelf=?", (target, group)
                            )
                expanded = self.expanded_folders()
                self.settings.setValue(EXPANDED_FOLDERS_KEY, sorted(
                    new + path[len(old):] if path == old or path.startswith(old + "/") else path
                    for path in expanded
                ))
                self.group = new
            elif action == remove:
                with self.catalog.db:
                    self.catalog.db.execute(
                        "DELETE FROM shelves WHERE name=? AND NOT EXISTS "
                        "(SELECT 1 FROM library_files WHERE shelf=?) AND NOT EXISTS "
                        "(SELECT 1 FROM shelves WHERE instr(name,?||'/')=1)",
                        (old, old, old),
                    )
                self.group = old.rpartition("/")[0]
            else:
                return
        except (ValueError, sqlite3.Error) as exc:
            QMessageBox.warning(self, "Carpeta virtual", str(exc))
        self.reload()

    def order_series(self, shelf):
        dialog = QDialog(self)
        dialog.setWindowTitle("Ordenar tomos")
        layout = QVBoxLayout(dialog)
        volumes = QListWidget()
        volumes.setDragDropMode(QAbstractItemView.InternalMove)
        volumes.setDefaultDropAction(Qt.MoveAction)
        for path in self.catalog.volumes(shelf):
            item = QListWidgetItem(self.catalog.display_name(path), volumes)
            item.setData(Qt.UserRole, path)
            item.setToolTip(path)
        layout.addWidget(QLabel("Arrastra los tomos a su posición de lectura."))
        layout.addWidget(volumes)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() == QDialog.Accepted:
            self.catalog.order_volumes(
                shelf, [volumes.item(i).data(Qt.UserRole) for i in range(volumes.count())]
            )

    def group_files(self, paths):
        if not paths:
            QMessageBox.information(self, "Agrupar accesos", "Selecciona uno o más archivos.")
            return
        folders = self.catalog.shelves()
        choices = ["/"] + ["/" + f for f in folders[1:]]
        answer, ok = QInputDialog.getItem(
            self, "Agrupar accesos", "Carpeta virtual de destino", choices, 0, False
        )
        if ok:
            self.catalog.assign(paths, answer[1:])
            if not self.favorites:
                self.group = answer[1:]
            self.reload()

    def confirm_removal(self, paths, *, recycle):
        if not paths:
            return False
        target = Path(paths[0]).name if len(paths) == 1 else f"{len(paths)} archivos"
        box = QMessageBox(self)
        box.setTextFormat(Qt.PlainText)
        box.setWindowTitle("Borrar del dispositivo" if recycle else "Dejar de gestionar")
        box.setIcon(QMessageBox.Warning if recycle else QMessageBox.Question)
        if recycle:
            box.setText(f"¿Enviar {target} a la Papelera de reciclaje?")
            box.setInformativeText(
                "Se moverán los archivos originales y se retirarán sus accesos de B-Library."
            )
        else:
            box.setText(f"¿Dejar de gestionar {target}?")
            box.setInformativeText(
                "Se retirarán los accesos de la colección. Los archivos seguirán en su ubicación."
            )
        box.setDetailedText("\n".join(map(str, paths)))
        confirm = box.addButton(
            "Enviar a la Papelera" if recycle else "Dejar de gestionar", QMessageBox.DestructiveRole
        )
        cancel = box.addButton("Cancelar", QMessageBox.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is confirm

    def forget(self, paths):
        if self.confirm_removal(paths, recycle=False):
            self.catalog.forget(paths)
            self.changed.emit()

    @staticmethod
    def move_to_trash(path):
        file = QFile(str(path))
        if not file.moveToTrash():
            raise OSError(file.errorString())

    def trash_files(self, paths):
        if not self.confirm_removal(paths, recycle=True):
            return
        failures = []
        for path in paths:
            try:
                self.catalog.recycle(path, self.move_to_trash)
            except (OSError, ValueError, sqlite3.Error) as exc:
                failures.append(f"{path} — {exc}")
        self.changed.emit()
        moved = len(paths) - len(failures)
        self.status.setText(f"Archivos enviados a la Papelera: {moved}.")
        if failures:
            QMessageBox.warning(
                self,
                "No se pudo completar el envío a la Papelera",
                f"Archivos enviados: {moved} de {len(paths)}.\n\n" + "\n".join(failures),
            )

    def import_files(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Importar accesos", "",
            FILE_FILTER
        )
        try:
            self.catalog.add(paths, self.group)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Importación", str(exc))
        self.reload()

    def extract_archive(self, path):
        source = Path(path).resolve()
        location = QFileDialog.getExistingDirectory(
            self, f"Extraer {source.name} en…", str(source.parent)
        )
        if not location:
            return
        row = self.catalog.db.execute(
            "SELECT shelf FROM library_files WHERE path=?", (str(source),)
        ).fetchone()
        shelf = row[0] if row else self.group
        job = ExtractJob(source, location, self)
        progress = QProgressDialog(f"Extrayendo {source.name}…", "", 0, 0, self)
        progress.setCancelButton(None)
        progress.setWindowFlag(Qt.WindowCloseButtonHint, False)
        job.finished.connect(progress.accept)
        job.start()
        progress.exec()
        job.wait()
        output, error = job.output, job.error
        job.deleteLater()
        progress.deleteLater()
        if error:
            QMessageBox.warning(self, "No se pudo extraer el archivo", error)
            return
        try:
            added = self.catalog.scan_folders([output], shelf)
        except (OSError, ValueError, sqlite3.Error) as exc:
            QMessageBox.warning(
                self, "Archivos extraídos", f"Contenido guardado en {output}\n\nNo se pudo actualizar la colección.\n{exc}"
            )
            return
        self.reload()
        self.status.setText(f"Extracción completada · {added} archivos añadidos a la colección.")
        self.status.setToolTip(str(output))

    def import_folder(self):
        path = QFileDialog.getExistingDirectory(self, "Importar carpeta como accesos")
        if not path:
            return
        root = Path(path)
        try:
            name = root.name or root.anchor.strip("\\\\:").split("\\\\")[-1]
            top = "/".join(filter(None, (self.group, folder_name(name))))
            self.catalog.scan_folders([root], top)
            self.group = ""
        except (OSError, ValueError, sqlite3.Error) as exc:
            QMessageBox.warning(self, "Importación", str(exc))
        self.reload()

    def refresh_folder(self):
        if not self.group or self.favorites:
            return
        title = "Recargar carpeta"
        try:
            sources = self.catalog.folder_sources(self.group)
            roots = [source for source in sources if source.is_dir()]
            unavailable = len(sources) - len(roots)
            if not sources and (detected := self.catalog.infer_folder_source(self.group)):
                roots = [detected]
            if not roots:
                location = QFileDialog.getExistingDirectory(
                    self, f"Elige la carpeta de Windows para «{self.group.rsplit('/', 1)[-1]}»"
                )
                if not location:
                    return
                roots = [Path(location)]
            paths = self.selected()
            added = self.catalog.scan_folders(roots, self.group)
            self.reload()
            self.restore_selection(paths)
            message = f"Títulos nuevos: {added}." if added else "No se encontraron títulos nuevos."
            if 0 < unavailable < len(sources):
                message += f" Ubicaciones inaccesibles: {unavailable}."
            self.status.setText(message)
        except (OSError, ValueError, sqlite3.Error) as exc:
            QMessageBox.warning(self, title, str(exc))

    def centralize(self, *, paths=None):
        if self.smart_name and paths is None:
            paths = [self.model.item(row).data() for row in range(self.model.rowCount())]
        selection = paths is not None
        scope = "" if selection else self.group
        if selection and not paths:
            return
        title = "Mover archivos en el dispositivo" if selection else f"Centralizar {scope or 'toda la biblioteca'} en…"
        dest = QFileDialog.getExistingDirectory(self, title)
        if not dest:
            return
        try:
            plan = self.catalog.plan(scope, dest, paths=paths)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, title, str(exc))
            return
        dirs, moves = plan
        if selection and not moves:
            QMessageBox.information(self, title, "Los archivos seleccionados ya están en esa carpeta.")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Confirmar movimiento" if selection else "Confirmar centralización")
        dlg.resize(740, 430)
        layout = QVBoxLayout(dlg)
        scope_label = "Selección" if selection else (scope or "Toda la biblioteca")
        layout.addWidget(QLabel(f"{scope_label} · {len(moves)} archivos a mover"))
        details = QPlainTextEdit()
        details.setReadOnly(True)
        details.setPlainText(
            "Carpetas de destino\n"
            + "\n".join(map(str, dirs))
            + "\n\nOrigen → destino\n"
            + "\n\n".join(f"{a}\n→ {b}" for a, b in moves)
        )
        layout.addWidget(details)
        buttons = QDialogButtonBox()
        buttons.addButton(
            "Mover archivos" if moves else "Crear carpetas", QDialogButtonBox.AcceptRole
        )
        cancel = buttons.addButton("Cancelar", QDialogButtonBox.RejectRole)
        cancel.setDefault(True)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        layout.addWidget(buttons)
        if dlg.exec() != QDialog.Accepted:
            return
        path = self.catalog.db.execute("PRAGMA database_list").fetchone()[2]
        self.job = MoveJob(path, scope, dest, plan, self, paths=paths)
        progress = QProgressDialog("Preparando archivos…", "Detener", 0, max(1, len(moves)), self)
        progress.setWindowTitle(title)
        progress.setWindowModality(Qt.ApplicationModal)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.canceled.connect(self.job.requestInterruption)
        self.job.progress.connect(lambda n, p: (progress.setLabelText(p), progress.setValue(n)))
        self.job.finished.connect(progress.accept)
        self.job.start()
        progress.exec()
        self.job.requestInterruption()
        self.job.wait()
        error = self.job.error
        count = self.job.count
        self.job.deleteLater()
        self.job = None
        self.catalog.recover()
        self.reload()
        self.changed.emit()
        text = f"Archivos movidos: {count}."
        if error:
            QMessageBox.warning(self, "Movimiento interrumpido", text + "\n" + error)
        else:
            QMessageBox.information(self, "Movimiento completado", text)
