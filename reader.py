import sys

# A cover process only needs the library UI when rendering an ebook, never
# the main window or its panels. Dispatch before importing the desktop UI.
if __name__ == "__main__" and sys.argv[1:] == ["--ocr-worker"]:
    from pdf_ocr_worker import main as ocr_main
    sys.exit(ocr_main())

if __name__ == "__main__" and sys.argv[1:2] == ["--cover-worker"] and len(sys.argv) == 3:
    from cover_worker import run

    sys.exit(run(sys.argv[2]))

import ctypes
import sqlite3
import unicodedata
from pathlib import Path
from functools import cached_property

from portable_profile import library_database, portable_root

from PySide6.QtCore import QPersistentModelIndex, QRect, QRectF, QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QLinearGradient,
    QPainterPath,
    QPen,
    QIcon,
    QImage,
    QKeySequence,
    QPainter,
    QPixmap,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QGridLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QAbstractItemView,
    QSplitter,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from archives import ARCHIVE_FORMATS
from authorship import CreditError, verify_credit_label, verify_executable_credit
from books import Book
from catalog import Catalog, FILE_FILTER, FORMATS
from collection import Collection
from cover_loader import CoverLoader
from folder_settings import SettingsDialog
from guided_tour import GuidedTour, SEEN_KEY
from theme import ASSETS, THEMES, active_theme, ButtonGlyph, SearchField, apply_theme, brand_wordmark, collection_title_style, cover_art, glyph, is_floyd, is_puebla


def folded(text):
    return "".join(
        ch for ch in unicodedata.normalize("NFD", text.casefold()) if not unicodedata.combining(ch)
    )


def tags(text):
    result = {}
    for part in text.split(","):
        label = " ".join(part.split())
        if label:
            result.setdefault(folded(label), label)
    return result


def pixmap(image):
    data = image.convert("RGBA")
    return QPixmap.fromImage(
        QImage(
            data.tobytes(), data.width, data.height, data.width * 4, QImage.Format.Format_RGBA8888
        ).copy()
    )


def label(text, role=""):
    w = QLabel(text)
    w.setTextFormat(Qt.PlainText)
    w.setObjectName(role)
    return w


def button(text, action, role="", toggle=False, symbol=None):
    w = QPushButton(text)
    w.setObjectName(role)
    w.setCheckable(toggle)
    w.setCursor(Qt.PointingHandCursor)
    if symbol:
        ButtonGlyph(w, symbol)
    w.clicked.connect(lambda: action())
    return w


def surface(layout_type, role="panel"):
    w = QFrame()
    w.setObjectName(role)
    layout = layout_type(w)
    layout.setContentsMargins(10, 6, 10, 6)
    layout.setSpacing(6)
    return w, layout


def clear_layout(layout):
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().deleteLater()


def keep_preview(cache, key, index, icon, placeholder):
    index.model().setData(index, icon, Qt.DecorationRole)
    cache[key] = index
    if len(cache) > 96:
        old = cache.pop(next(iter(cache)))
        if old.isValid():
            old.model().setData(old, placeholder, Qt.DecorationRole)
            old.model().setData(old, False, Qt.UserRole + 1)


class Hero(QFrame):
    resumed = Signal(str)

    def __init__(self, import_files, import_folder):
        super().__init__()
        self.load_art()
        self.setObjectName("libraryHero")
        self.club_crest = QApplication.windowIcon() if is_puebla() else None
        self.path = None
        self.caption = ""
        self.compact = None
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(24, 10, 16, 10)
        self.grid.setVerticalSpacing(4)
        self.title = label("Mi colección", "title")
        self.hint = label("")
        self.hint.setMinimumWidth(0)
        self.actions = QWidget()
        row = QHBoxLayout(self.actions)
        row.setContentsMargins(0, 0, 0, 0)
        self.resume = button(
            "Continuar leyendo", lambda: self.resumed.emit(self.path), "primary", symbol="resume"
        )
        row.addWidget(self.resume)
        self.import_button = button("Importar archivos…", import_files, symbol="import")
        row.addWidget(self.import_button)
        row.addWidget(button("Importar carpeta…", import_folder, symbol="folder"))
        row.addStretch()
        self.set_compact(False)

    def load_art(self):
        self.art = QPixmap(str(cover_art()))
        self.backdrop = None
        if active_theme() == "flcl":
            self.backdrop = QPixmap(str(ASSETS / "flcl/backdrop.webp"))
            # Feather the edge once, so scrolling and resizing only draw pixmaps.
            layer = QPixmap(self.art.size())
            layer.fill(Qt.transparent)
            painter = QPainter(layer)
            painter.drawPixmap(0, 0, self.art)
            painter.setCompositionMode(QPainter.CompositionMode_DestinationIn)
            feather = QLinearGradient(0, 0, self.art.width() * .17, 0)
            feather.setColorAt(0, Qt.transparent)
            feather.setColorAt(1, Qt.black)
            painter.fillRect(layer.rect(), feather)
            painter.end()
            self.art = layer

    def set_latest(self, recent):
        self.path = recent[0] if recent else None
        self.caption = (
            f"{recent[2] or Path(self.path).stem}   ·   Pág. {recent[1]+1}"
            if recent
            else "Organiza tus libros, cómics y manga en carpetas."
        )
        self.resume.setVisible(bool(recent))
        self.resume.setToolTip(self.caption)
        self.import_button.setObjectName("" if recent else "primary")
        self.import_button.style().unpolish(self.import_button)
        self.import_button.style().polish(self.import_button)
        self.import_button.findChild(ButtonGlyph).refresh()
        self.update_caption()

    def set_compact(self, compact):
        if self.compact == compact:
            return
        self.compact = compact
        self.hint.setVisible(not compact)
        self.title.setStyleSheet(collection_title_style(compact))
        for w in (self.title, self.hint, self.actions):
            self.grid.removeWidget(w)
        self.grid.setRowStretch(0, 0 if compact else 1)
        self.grid.setRowStretch(4, 0 if compact else 1)
        self.grid.addWidget(self.title, 1, 0)
        self.grid.addWidget(self.hint, 2, 0)
        self.grid.addWidget(self.actions, 1 if compact else 3, 1 if compact else 0)
        self.grid.setColumnStretch(0, 0 if compact else 1)
        self.grid.setColumnStretch(1, 1 if compact else 0)
        self.setFixedHeight(64 if compact else (180 if is_floyd() else 158))
        self.update_caption()

    def update_caption(self):
        width = max(200, int(self.width() * 0.55))
        self.hint.setText(self.hint.fontMetrics().elidedText(self.caption, Qt.ElideMiddle, width))
        self.hint.setToolTip(self.caption)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_caption()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        source = self.art.rect()
        ratio = self.width() / max(1, self.height())
        if source.width() / source.height() > ratio:
            width = round(source.height() * ratio)
            source.setLeft(round((source.width() - width) * 0.72))
            source.setWidth(width)
        else:
            height = round(source.width() / ratio)
            source.setTop(round((source.height() - height) * 0.42))
            source.setHeight(height)
        painter.setRenderHint(QPainter.Antialiasing)
        bounds = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        frame = QPainterPath()
        frame.addRoundedRect(bounds, 12, 12)
        painter.setClipPath(frame)
        if is_puebla():
            painter.fillRect(self.rect(), QColor("#f4f7fa"))
            art_width = min(self.width(), self.height() * self.art.width() / max(1, self.art.height()))
            art_height = art_width * self.art.height() / max(1, self.art.width())
            art_rect = QRectF(self.width() - art_width, (self.height() - art_height) / 2, art_width, art_height)
            painter.drawPixmap(art_rect, self.art, QRectF(self.art.rect()))
            size = round(art_height * .77)
            crest_box = QRect(round(art_rect.right() - art_width * .24 - size / 2),
                             (self.height() - size) // 2, size, size)
            self.club_crest.paint(painter, crest_box)
        elif self.backdrop is not None:
            painter.drawPixmap(self.rect(), self.backdrop)
            # Keep the faces at their drawn proportions across window sizes.
            width = min(self.width() * .66, self.height() * 3.85)
            height = width * self.art.height() / self.art.width()
            target = QRectF(self.width() - width, (self.height() - height) * .40, width, height)
            painter.drawPixmap(target, self.art, QRectF(self.art.rect()))
        elif is_floyd():
            # Frame the whole prism to the right of the library controls.
            painter.fillRect(self.rect(), Qt.black)
            art_width = min(self.width(), max(round(self.width() * .68), self.height() * 3))
            art_height = round(art_width * self.art.height() / max(1, self.art.width()))
            art_rect = QRectF(self.width() - art_width, (self.height() - art_height) / 2, art_width, art_height)
            painter.drawPixmap(art_rect, self.art, QRectF(self.art.rect()))
        else:
            painter.drawPixmap(self.rect(), self.art, source)
            shade = QLinearGradient(0, 0, self.width() * 0.72, 0)
            shade.setColorAt(0, QColor(14, 18, 25, 225))
            shade.setColorAt(0.48, QColor(14, 18, 25, 174))
            shade.setColorAt(1, QColor(14, 18, 25, 0))
            painter.fillRect(self.rect(), shade)
        border = "#2a6694" if is_puebla() else "#303030" if is_floyd() else "#598078" if self.backdrop is not None else "#494843"
        painter.setPen(QPen(QColor(border), 1))
        painter.drawPath(frame)


class Scenes(QFrame):
    chosen = Signal(str, int)
    edit_requested = Signal(str, int)
    delete_requested = Signal(list)

    def __init__(self, library, previews=None):
        super().__init__()
        self.library = library
        self.previews = previews
        self.scene_images = {}
        self.visible_scenes = {}
        self.rows = []
        self.setObjectName("panel")
        layout = QVBoxLayout(self)
        heading = QHBoxLayout()
        layout.addLayout(heading)
        heading.addWidget(label("Escenas" if library else "Marcadores", "section"))
        heading.addStretch()
        if library:
            self.manage = QPushButton("Gestionar escenas")
            self.manage.setCheckable(True)
            ButtonGlyph(self.manage, "manage")
            heading.addWidget(self.manage)
            self.edit = button("Editar…", self.edit_selected, symbol="edit")
            self.delete = button("Eliminar…", self.delete_selected, symbol="delete")
            heading.addWidget(self.edit)
            heading.addWidget(self.delete)

        filters = QHBoxLayout() if library else QVBoxLayout()
        self.query = SearchField("Buscar por nombre…")
        self.tag = QComboBox()
        filters.addWidget(self.query)
        filters.addWidget(self.tag)
        layout.addLayout(filters)
        self.status = label("")
        layout.addWidget(self.status)
        self.list = QTreeWidget()
        self.list.setRootIsDecorated(False)
        self.list.setAlternatingRowColors(True)
        self.list.setHeaderLabels(
            ["Escena", "Cómic", "Etiquetas", "Pág."] if library else ["Escena", "Pág."]
        )
        self.list.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.list.header().setStretchLastSection(False)
        self.list.header().setSectionResizeMode(
            self.list.columnCount() - 1, QHeaderView.ResizeToContents
        )
        layout.addWidget(self.list)
        if previews is not None:
            self.list.setIconSize(QSize(72, 48))
            self.list.setUniformRowHeights(True)
            self.preview_timer = QTimer(self, singleShot=True, interval=45)
            self.preview_timer.timeout.connect(self.load_previews)
            self.list.verticalScrollBar().valueChanged.connect(lambda: self.preview_timer.start())
            self.list.viewport().installEventFilter(self)
        self.query.textChanged.connect(self.filter)
        self.tag.currentIndexChanged.connect(self.filter)
        self.list.itemClicked.connect(self.activate)
        self.list.itemActivated.connect(self.activate)

        if library:
            self.manage.toggled.connect(self.set_managing)
            self.list.itemSelectionChanged.connect(self.update_actions)
            self.set_managing(False)

    def eventFilter(self, obj, event):
        if self.previews and obj is self.list.viewport():
            if event.type() in (QEvent.Show, QEvent.Resize):
                self.preview_timer.start()
            elif event.type() == QEvent.Hide:
                self.preview_timer.stop()
                self.visible_scenes.clear()
                self.previews.cancel(self)
        return super().eventFilter(obj, event)

    def load_previews(self):
        self.visible_scenes.clear()
        if not self.list.isVisible():
            self.previews.cancel(self)
            return
        area = self.list.viewport().rect()
        item = self.list.itemAt(2, 2) or self.list.topLevelItem(0)
        while item and self.list.visualItemRect(item).intersects(area):
            if not item.data(0, Qt.UserRole + 1):
                key = tuple(item.data(0, Qt.UserRole))
                self.visible_scenes[key] = QPersistentModelIndex(self.list.indexFromItem(item))
            item = self.list.itemBelow(item)
        self.previews.request(self, self.visible_scenes, self.preview_loaded)

    def preview_loaded(self, key, icon, missing):
        index = self.visible_scenes.get(key)
        if index is not None and index.isValid():
            index.model().setData(index, True, Qt.UserRole + 1)
            if not icon.isNull():
                keep_preview(self.scene_images, key, index, icon, glyph("scenes"))

    def set_managing(self, active):
        self.edit.setVisible(active)
        self.delete.setVisible(active)
        self.list.setSelectionMode(
            QAbstractItemView.ExtendedSelection if active else QAbstractItemView.SingleSelection
        )
        self.list.clearSelection()
        self.update_actions()

    def update_actions(self):
        count = len(self.list.selectedItems())
        self.edit.setEnabled(count == 1)
        self.delete.setEnabled(count > 0)

    def edit_selected(self):
        selected = self.list.selectedItems()
        if len(selected) == 1:
            self.edit_requested.emit(*selected[0].data(0, Qt.UserRole))

    def delete_selected(self):
        self.delete_requested.emit(
            [item.data(0, Qt.UserRole) for item in self.list.selectedItems()]
        )

    def activate(self, item, column):
        if self.library and self.manage.isChecked():
            return
        path, page = item.data(0, Qt.UserRole)
        self.chosen.emit(path, page)

    def reload(self, rows, reset=False, titles=None):
        self.rows = [(p, i, name, tags(raw)) for p, i, name, raw in rows]
        paths = {row[0] for row in self.rows}
        titles = {p: (titles or {}).get(p) or Path(p).name for p in paths}
        counts = {}
        for path in paths:
            key = titles[path].casefold()
            counts[key] = counts.get(key, 0) + 1
        self.titles = {
            p: f"{titles[p]} · {p}" if counts[titles[p].casefold()] > 1 else titles[p]
            for p in paths
        }
        values = {}
        for _, _, _, group in self.rows:
            values.update(group)
        old = None if reset else self.tag.currentData()
        self.tag.blockSignals(True)
        self.tag.clear()
        self.tag.addItem("Todas las etiquetas", "")
        for key in sorted(values):
            self.tag.addItem(values[key], key)
        self.tag.setCurrentIndex(max(0, self.tag.findData(old)))
        self.tag.blockSignals(False)
        if reset:
            self.query.clear()
        self.filter()

    def filter(self):
        query, tag = folded(self.query.text().strip()), self.tag.currentData()
        active = bool(query or tag)
        self.list.clear()
        for path, page, name, group in self.rows:
            if query not in folded(name) or (tag and tag not in group):
                continue
            title = name or f"Página {page+1}"
            group_text = ", ".join(group.values())
            values = (
                [title, self.titles[path], group_text, str(page + 1)]
                if self.library
                else [title + (" · " + group_text if group_text else ""), str(page + 1)]
            )
            item = QTreeWidgetItem(self.list, values)
            if self.previews:
                item.setIcon(0, glyph("scenes"))
            item.setData(0, Qt.UserRole, (path, page))
            item.setToolTip(0, title + (" · " + group_text if group_text else ""))
            if self.library:
                item.setToolTip(1, path)
        if self.previews and self.list.isVisible():
            self.preview_timer.start()
        count = self.list.topLevelItemCount()
        self.status.setText(
            f"{count} escenas" if count else "Sin coincidencias" if active else "Sin marcadores"
        )


class Reader(QMainWindow):
    def __init__(self, document=None):
        super().__init__()
        self.resize(1040, 740)
        self.setMinimumSize(760, 440)
        self.setAcceptDrops(True)
        self.book = None
        self.tour = None
        self.index = 0
        self.zoom = 1.0
        self.seen_images = {}
        self.visible_seen_covers = {}
        self.draw_timer = QTimer(self, singleShot=True)
        self.draw_timer.timeout.connect(self.draw)
        self.thumb_timer = QTimer(self, singleShot=True)
        self.thumb_timer.timeout.connect(self.load_thumbnail)
        root = QWidget()
        root.setObjectName("body")
        self.setCentralWidget(root)
        main = QVBoxLayout(root)
        main.setContentsMargins(14, 8, 14, 10)
        main.setSpacing(8)
        self.bar, bar = surface(QHBoxLayout, "bar")
        self.brand_mark = mark = label("")
        mark.setPixmap(self.windowIcon().pixmap(34, 34))
        bar.addWidget(mark)
        brand = QVBoxLayout()
        brand.setContentsMargins(0, 0, 0, 0)
        brand.setSpacing(0)
        self.wordmark = brand_wordmark()
        brand.addWidget(self.wordmark)
        credit = QLabel('Por <a href="https://github.com/BeatNiz" style="color:#edb687">BEATNIZ</a>')
        credit.setObjectName("authorCredit")
        credit.setTextFormat(Qt.RichText)
        credit.setOpenExternalLinks(True)
        credit.setTextInteractionFlags(Qt.TextBrowserInteraction)
        credit.setAccessibleName("Por BeatNiz. Ver perfil en GitHub")
        credit.setToolTip("Ver el perfil de BeatNiz en GitHub")
        brand.addWidget(credit)
        bar.addLayout(brand)
        bar.addStretch()
        self.pick_button = button("Abrir…", self.pick, symbol="open")
        self.pick_button.setToolTip("Abrir un libro (Ctrl+O)")
        bar.addWidget(self.pick_button)
        self.transfer = QPushButton("Importar / Exportar")
        ButtonGlyph(self.transfer, "transfer")
        bar.addWidget(self.transfer)
        self.home_button = button("Biblioteca", self.home, symbol="library")
        self.full_button = button("Pantalla completa", self.fullscreen, symbol="full")
        bar.addWidget(self.home_button)
        bar.addWidget(self.full_button)
        self.settings_button = button("Ajustes", self.open_settings, symbol="manage")
        bar.addWidget(self.settings_button)
        main.addWidget(self.bar)
        verify_credit_label(self.bar)
        database = library_database()
        self.db = sqlite3.connect(database)
        self.cover_loader = CoverLoader(self, database)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS recent(path TEXT PRIMARY KEY, page INTEGER, used INTEGER)"
            )
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS reading_modes(path TEXT PRIMARY KEY, manga INTEGER NOT NULL, spread INTEGER NOT NULL)"
            )
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS bookmarks(path TEXT NOT NULL, page INTEGER NOT NULL, PRIMARY KEY(path,page))"
            )
            cols = {r[1] for r in self.db.execute("PRAGMA table_info(bookmarks)")}
            for col in ("name", "tags"):
                if col not in cols:
                    self.db.execute(
                        f"ALTER TABLE bookmarks ADD COLUMN {col} TEXT NOT NULL DEFAULT ''"
                    )
        self.catalog = Catalog(self.db, portable_root=portable_root())
        self.stack = QStackedWidget()
        main.addWidget(self.stack)
        self.library = QWidget()
        self.tabs = QTabWidget()
        self.stack.addWidget(self.tabs)
        self.collection = Collection(self.catalog, cover_loader=self.cover_loader, defer_load=bool(document))
        self.collection_header = Hero(self.collection.import_files, self.collection.import_folder)
        self.collection_header.resumed.connect(self.open_book)
        self.collection.layout().insertWidget(0, self.collection_header)
        self.collection.opened.connect(self.open_book)
        self.collection.changed.connect(self.home)
        self.collection.reading_changed.connect(self.reload_seen)
        self.tabs.addTab(self.collection, glyph("library", "active"), "Mi colección")
        self.favorites = Collection(self.catalog, favorites=True, cover_loader=self.cover_loader)
        self.favorites.opened.connect(self.open_book)
        self.favorites.changed.connect(self.home)
        self.favorites.reading_changed.connect(self.reload_seen)
        self.tabs.addTab(self.favorites, glyph("favorite"), "Favoritos")
        self.tabs.addTab(self.library, glyph("scenes"), "Escenas y vistos")
        for title in ("HT", "PE", "Conversor"):
            self.tabs.setTabVisible(self.tabs.addTab(QWidget(), title), False)
        self.ht_tab = QPushButton("HT")
        self.ht_tab.setObjectName("studioTab")
        self.ht_tab.setIcon(glyph("edit", "mint"))
        self.ht_tab.setCheckable(True)
        self.ht_tab.setShortcut("Alt+H")
        self.ht_tab.setAccessibleName("HT · Herramientas para Tradumaquetas")
        self.ht_tab.setToolTip(self.ht_tab.accessibleName())
        self.ht_tab.clicked.connect(self.select_studio)
        self.pe_tab = QPushButton("PE")
        self.pe_tab.setObjectName("pdfTab")
        self.pe_tab.setIcon(glyph("details", "active"))
        self.pe_tab.setCheckable(True)
        self.pe_tab.setShortcut("Alt+P")
        self.pe_tab.setAccessibleName("PE · PDF Editor")
        self.pe_tab.setToolTip(self.pe_tab.accessibleName())
        self.pe_tab.clicked.connect(self.select_pdf_editor)
        self.converter_tab = QPushButton("Conversor")
        self.converter_tab.setObjectName("converterTab")
        self.converter_tab.setIcon(glyph("transfer"))
        self.converter_tab.setCheckable(True)
        self.converter_tab.setAccessibleName("Conversor de imágenes")
        self.converter_tab.setToolTip("Crear un CBZ, CBR o PDF a partir de imágenes")
        self.converter_tab.clicked.connect(self.select_converter)
        corner = QWidget()
        group = QHBoxLayout(corner)
        group.setContentsMargins(0, 0, 0, 0)
        group.setSpacing(5)
        group.addWidget(self.ht_tab)
        group.addWidget(self.pe_tab)
        group.addWidget(self.converter_tab)
        self.tabs.setCornerWidget(corner, Qt.TopRightCorner)
        self.collection.pdf_requested.connect(self.edit_pdf)
        self.favorites.pdf_requested.connect(self.edit_pdf)
        self.collection.letter_requested.connect(self.edit_in_studio)
        self.favorites.letter_requested.connect(self.edit_in_studio)
        self.tabs.setIconSize(QSize(18, 18))
        self.tabs.currentChanged.connect(self.library_tab_changed)
        self.transfer.setMenu(self.collection.menu(self.transfer))
        self.transfer.menu().aboutToShow.connect(
            lambda: self.tabs.setCurrentWidget(self.collection)
        )
        home = QVBoxLayout(self.library)
        split = QSplitter(Qt.Vertical)
        home.addWidget(split)
        self.search = Scenes(True, self.cover_loader)
        split.addWidget(self.search)
        self.search.chosen.connect(self.open_book)
        self.search.edit_requested.connect(self.edit_scene)
        self.search.delete_requested.connect(self.delete_scenes)
        panel, seen_layout = surface(QVBoxLayout)
        split.addWidget(panel)
        bar = QHBoxLayout()
        seen_layout.addLayout(bar)
        bar.addWidget(label("Vistos", "section"))
        bar.addStretch()
        self.resume = button("Continuar leyendo", self.resume_seen, symbol="resume")
        self.remove_seen = button(
            "Quitar de vistos", lambda: self.remove_from_seen(self.selected_seen_paths()), symbol="remove"
        )
        self.remove_seen.setToolTip("Quitar del historial los títulos seleccionados")
        self.clear_seen = button("Vaciar historial…", self.clear_history, symbol="delete")
        for control in (self.resume, self.remove_seen, self.clear_seen):
            bar.addWidget(control)
        self.seen = QTreeWidget()
        self.seen.setContextMenuPolicy(Qt.CustomContextMenu)
        self.seen.customContextMenuRequested.connect(self.seen_menu)
        self.seen.setRootIsDecorated(False)
        self.seen.setHeaderLabels(["Título", "Última página"])
        self.seen.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.seen.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.seen.setIconSize(QSize(32, 40))
        self.seen.itemActivated.connect(lambda item, _: self.open_book(item.data(0, Qt.UserRole)))
        self.seen.itemSelectionChanged.connect(self.update_seen_actions)
        seen_layout.addWidget(self.seen)
        self.cover_timer = QTimer(self, singleShot=True)
        self.cover_timer.timeout.connect(self.seen_cover)
        self.seen.verticalScrollBar().valueChanged.connect(lambda: self.cover_timer.start(40))
        split.setSizes([330, 240])
        self.build_reader()
        self.shortcuts = []
        for key, fn in [
            ("Ctrl+O", self.pick),
            ("Ctrl+F", self.focus_search),
            ("Ctrl+G", self.jump),
            ("F11", self.fullscreen),
            ("F2", self.edit_mark),
        ]:
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(fn)
            self.shortcuts.append(shortcut)
        self.home(initial=True)
        if document:
            self.open_book(document)
            if self.book is None:
                self.collection.reload()

    def build_reader(self):
        self.reading = QWidget()
        self.stack.addWidget(self.reading)
        layout = QVBoxLayout(self.reading)
        toolbar, tools = surface(QHBoxLayout)
        controls = [
            ("Miniaturas", self.toggle_thumbs),
            ("Doble página", self.set_mode),
            ("Manga", self.set_mode),
            ("Marcadores", self.toggle_marks),
        ]
        buttons = []
        for (text, fn), symbol in zip(controls, ("grid", "spread", "manga", "bookmark")):
            b = button(text, fn, toggle=True, symbol=symbol)
            tools.addWidget(b)
            buttons.append(b)
        self.tb, self.double, self.manga, self.mb = buttons
        tools.addStretch()
        self.next_tome = button(
            "Leer el siguiente", lambda: self.open_book(self.following), symbol="resume"
        )
        tools.addWidget(self.next_tome)
        self.next_tome.hide()
        layout.addWidget(toolbar)
        body = QHBoxLayout()
        layout.addLayout(body, 1)
        self.thumbs = QListWidget()
        self.thumbs.setFixedWidth(125)
        self.thumbs.setUniformItemSizes(True)
        self.thumbs.setIconSize(QSize(84, 96))
        self.thumbs.itemClicked.connect(lambda item: self.go(self.thumbs.row(item)))
        self.thumbs.verticalScrollBar().valueChanged.connect(lambda: self.thumb_timer.start(15))
        self.thumbs.hide()
        body.addWidget(self.thumbs)
        self.view = QScrollArea()
        self.view.setAlignment(Qt.AlignCenter)
        self.view.viewport().installEventFilter(self)
        self.view.installEventFilter(self)
        self.paper = QWidget()
        self.pages_layout = QHBoxLayout(self.paper)
        self.pages_layout.setContentsMargins(0, 0, 0, 0)
        self.pages_layout.setSpacing(6)
        self.labels = [QLabel(), QLabel()]
        for w in self.labels:
            self.pages_layout.addWidget(w)
        self.view.setWidget(self.paper)
        body.addWidget(self.view, 1)
        self.side, panel = surface(QVBoxLayout)
        self.side.setFixedWidth(226)
        self.mark_actions = QVBoxLayout()
        panel.addLayout(self.mark_actions)
        self.marks = Scenes(False, self.cover_loader)
        panel.addWidget(self.marks, 1)
        self.marks.chosen.connect(lambda path, page: self.go(page, True))
        panel.addWidget(button("Editar marcador…", self.edit_mark, symbol="edit"))
        self.side.hide()
        body.addWidget(self.side)
        footer, foot = surface(QHBoxLayout)
        self.left = button("", lambda: self.horizontal(-1))
        self.counter = button("", self.jump)
        self.right = button("", lambda: self.horizontal(1))
        for b in (self.left, self.counter, self.right):
            foot.addWidget(b)
        foot.addStretch()
        foot.addWidget(button("−", lambda: self.magnify(0.8)))
        self.percent = label("100 %")
        foot.addWidget(self.percent)
        foot.addWidget(button("+", lambda: self.magnify(1.25)))
        self.fit = button("Ajustar al ancho", self.toggle_fit, toggle=True, symbol="fit")
        foot.addWidget(self.fit)
        layout.addWidget(footer)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        layout.addWidget(self.progress)

    def home(self, *, initial=False):
        if self.isFullScreen():
            self.fullscreen()
        if self.book:
            self.book.close()
        self.book = None
        self.thumb_timer.stop()
        self.draw_timer.stop()
        self.stack.setCurrentWidget(self.tabs)
        if not initial:
            self.collection.reload()
            self.favorites.reload()
        self.update_library_bar()
        for b in (self.home_button, self.full_button):
            b.hide()
        self.history_pending = initial
        if initial:
            latest = self.db.execute(
                "SELECT r.path,r.page,f.title FROM active_recent r JOIN library_files f ON f.path=r.path "
                "ORDER BY r.used DESC,r.sequence DESC LIMIT 1"
            ).fetchone()
            self.collection_header.set_latest(latest)
        else:
            self.reload_scenes()
            self.reload_seen()

    def open_settings(self):
        dialog = SettingsDialog(self.collection.settings, self)
        if dialog.exec() == QDialog.Accepted and dialog.theme.currentData() != active_theme():
            app = QApplication.instance()
            apply_theme(app, dialog.theme.currentData())
            app.chrome.eventFilter(self, QEvent(QEvent.Show))
            self.setWindowIcon(app.windowIcon())
            self.brand_mark.setPixmap(app.windowIcon().pixmap(34, 34))
            self.wordmark.load(str(ASSETS / THEMES[active_theme()][2]))
            self.wordmark.setFixedSize(self.wordmark.renderer().defaultSize())
            for hero in self.findChildren(Hero):
                hero.load_art()
                hero.club_crest = app.windowIcon() if is_puebla() else None
                compact = hero.compact
                hero.compact = None
                hero.set_compact(compact)
                hero.update()
            for icon in self.findChildren(ButtonGlyph):
                icon.refresh()
            for panel in (self.collection, self.favorites):
                panel.empty.setObjectName("emptySleeve" if is_floyd() else "caption")
                panel.empty.style().polish(panel.empty)
            for i, symbol in enumerate(("library", "favorite", "scenes")):
                self.tabs.setTabIcon(i, glyph(symbol, "active" if self.tabs.currentIndex() == i else "idle"))
            if not self.book:
                self.update_library_bar()
        replay = dialog.tutorial_requested
        dialog.deleteLater()
        if replay:
            self.start_tutorial()

    def offer_tutorial(self):
        with self.db:
            first_launch = self.db.execute(
                "INSERT OR IGNORE INTO library_options(key,value) VALUES(?, '1')", (SEEN_KEY,)
            ).rowcount
        if first_launch:
            self.start_tutorial()

    def start_tutorial(self):
        if self.tour is not None:
            return
        self.tour = GuidedTour(self)
        self.tour.finished.connect(self.tutorial_finished)
        self.tour.start()

    def tutorial_finished(self):
        self.tour = None

    def add_specialist(self, widget, title):
        index = next(i for i in range(self.tabs.count()) if self.tabs.tabText(i) == title)
        placeholder = self.tabs.widget(index)
        self.tabs.removeTab(index)
        placeholder.deleteLater()
        self.tabs.setTabVisible(self.tabs.insertTab(index, widget, title), False)
        return widget

    @cached_property
    def ht(self):
        from ht_editor import LetteringEditor

        def manga_for(path):
            row = self.db.execute("SELECT manga FROM reading_modes WHERE path=?", (str(path),)).fetchone()
            return bool(row and row[0])

        return self.add_specialist(LetteringEditor(self.collection.settings, manga_for=manga_for), "HT")

    @cached_property
    def pe(self):
        from pdf_editor import PdfEditor

        return self.add_specialist(PdfEditor(), "PE")

    @cached_property
    def converter(self):
        from image_converter import ImageConverter

        return self.add_specialist(ImageConverter(), "Conversor")

    def select_studio(self):
        self.tabs.setCurrentWidget(self.ht)
        self.ht_tab.setChecked(True)

    def edit_in_studio(self, path):
        if self.ht.open_document(path):
            if self.book:
                self.home()
            self.select_studio()

    def select_converter(self):
        self.tabs.setCurrentWidget(self.converter)
        self.converter_tab.setChecked(True)

    def select_pdf_editor(self):
        self.tabs.setCurrentWidget(self.pe)
        self.pe_tab.setChecked(True)

    def edit_pdf(self, path):
        if self.pe.open_document(path):
            if self.book:
                self.home()
            self.select_pdf_editor()

    def update_library_bar(self):
        current = self.tabs.currentWidget()
        specialist = current in (self.__dict__.get('ht'), self.__dict__.get('pe'), self.__dict__.get('converter'))
        self.converter_tab.setChecked(current is self.__dict__.get('converter'))
        self.ht_tab.setChecked(current is self.__dict__.get('ht'))
        self.pe_tab.setChecked(current is self.__dict__.get('pe'))
        self.pick_button.setVisible(not specialist)
        self.transfer.setVisible(not specialist)
        section = self.tabs.tabText(self.tabs.currentIndex()) if specialist else "Biblioteca"
        name = "B-Library Puebla FC" if is_puebla() else "B-Library"
        self.setWindowTitle(f"{section} · {name}")

    def library_tab_changed(self, index):
        for i, symbol in enumerate(("library", "favorite", "scenes")):
            self.tabs.setTabIcon(i, glyph(symbol, "active" if index == i else "idle"))
        tab = self.tabs.widget(index)
        if tab is not self.library:
            self.cover_loader.cancel(self)
        if not self.book:
            self.update_library_bar()
        if tab is self.library and self.history_pending:
            self.reload_scenes()
            self.reload_seen()
            self.history_pending = False
        if self.tour is not None:
            if tab is self.favorites and not self.favorites.shelf_nodes:
                self.favorites.reload()
            return
        if tab is self.collection:
            self.collection.group = ""
            self.collection.reload()
        elif tab is self.favorites:
            self.favorites.reload()
        elif tab is self.library:
            self.cover_timer.start(30)

    def reload_scenes(self):
        rows = self.db.execute(
            "SELECT b.path,b.page,b.name,b.tags,f.title FROM bookmarks b JOIN library_files f "
            "ON f.path=b.path ORDER BY b.name,b.path,b.page"
        ).fetchall()
        self.search.reload((r[:4] for r in rows), titles={r[0]: r[4] for r in rows})

    def reload_seen(self):
        self.seen.clear()
        recent = self.db.execute(
            "SELECT r.path,r.page,f.title FROM active_recent r JOIN library_files f ON f.path=r.path "
            "ORDER BY r.used DESC,r.sequence DESC"
        ).fetchall()
        self.collection_header.set_latest(recent[0] if recent else None)
        for path, page, title in recent:
            item = QTreeWidgetItem(self.seen, [title or Path(path).name, str(page + 1)])
            item.setData(0, Qt.UserRole, path)
            item.setToolTip(0, path)
        self.update_seen_actions()
        self.clear_seen.setEnabled(self.seen.topLevelItemCount() > 0)
        self.cover_timer.start(30)

    def seen_cover(self):
        if not self.seen.isVisible():
            self.cover_loader.cancel(self)
            return
        item = self.seen.itemAt(2, 2) or self.seen.topLevelItem(0)
        self.visible_seen_covers.clear()
        while item and self.seen.visualItemRect(item).intersects(self.seen.viewport().rect()):
            if not item.data(0, Qt.UserRole + 1):
                path = item.data(0, Qt.UserRole)
                self.visible_seen_covers[path] = QPersistentModelIndex(self.seen.indexFromItem(item))
            item = self.seen.itemBelow(item)
        self.cover_loader.request(self, self.visible_seen_covers, self.seen_cover_loaded)

    def seen_cover_loaded(self, path, icon, _missing):
        index = self.visible_seen_covers.get(path)
        if index is not None and index.isValid():
            index.model().setData(index, True, Qt.UserRole + 1)
            if not icon.isNull():
                keep_preview(self.seen_images, path, index, icon, QIcon())

    def update_seen_actions(self):
        count = len(self.seen.selectedItems())
        self.resume.setEnabled(count == 1)
        self.remove_seen.setEnabled(count > 0)

    def selected_seen_paths(self):
        return [row.data(0, Qt.UserRole) for row in self.seen.selectedItems()]

    def resume_seen(self):
        paths = self.selected_seen_paths()
        if len(paths) == 1:
            self.open_book(paths[0])

    def seen_menu(self, point):
        item = self.seen.itemAt(point)
        if item is None:
            return
        if not item.isSelected():
            self.seen.clearSelection()
            self.seen.setCurrentItem(item)
        paths = self.selected_seen_paths()
        menu = QMenu(self)
        menu.addAction("Quitar de vistos", lambda: self.remove_from_seen(paths))
        menu.addSeparator()
        self.collection.fill_actions(menu, paths)
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(self.seen.viewport().mapToGlobal(point))

    def remove_from_seen(self, paths):
        self.catalog.hide_recent(paths)
        self.reload_seen()

    def clear_history(self):
        if (
            QMessageBox.question(
                self,
                "Vaciar historial",
                "¿Quitar todos los títulos de Vistos? Se conservarán los marcadores y las páginas de lectura.",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            == QMessageBox.Yes
        ):
            self.catalog.hide_recent()
            self.reload_seen()

    def edit_scene(self, path, page):
        row = self.db.execute(
            "SELECT name,tags FROM bookmarks WHERE path=? AND page=?", (path, page)
        ).fetchone()
        if row:
            self.mark_dialog(path, page, *row, False)

    def delete_scenes(self, scenes):
        if (
            scenes
            and QMessageBox.question(
                self,
                "Eliminar escenas",
                f"¿Eliminar los marcadores seleccionados ({len(scenes)})?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            == QMessageBox.Yes
        ):
            with self.db:
                self.db.executemany("DELETE FROM bookmarks WHERE path=? AND page=?", scenes)
            self.reload_scenes()

    def pick(self):
        if not self.book and self.tabs.currentWidget() in (self.__dict__.get('ht'), self.__dict__.get('pe'), self.__dict__.get('converter')):
            self.tabs.currentWidget().pick()
            return
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Abrir archivo",
            "",
            FILE_FILTER,
            options=QFileDialog.DontUseNativeDialog,
        )
        if path:
            self.open_book(path)

    def open_book(self, path, bookmark_page=None):
        if Path(path).suffix.lower() == ".bht":
            self.edit_in_studio(path)
            return
        if (
            not Path(path).is_file()
            and self.db.execute("SELECT 1 FROM library_files WHERE path=?", (str(path),)).fetchone()
        ):
            path = self.collection.locate(path)
            if not path:
                return
        if Path(path).suffix.lower() in ARCHIVE_FORMATS:
            panel = self.favorites if self.tabs.currentWidget() is self.favorites else self.collection
            panel.extract_archive(path)
            return
        try:
            book = Book(path)
        except Exception as exc:
            QMessageBox.warning(self, "No se pudo abrir el archivo", str(exc))
            return
        if bookmark_page is not None and not 0 <= bookmark_page < book.count:
            book.close()
            QMessageBox.warning(self, "Marcador fuera de rango", "La página guardada ya no existe.")
            return
        if self.book:
            self.book.close()
        self.book = book
        self.path = str(book.path)
        self.catalog.add([book.path])
        self.transfer.hide()
        self.stack.setCurrentWidget(self.reading)
        self.pick_button.show()
        for b in (self.home_button, self.full_button):
            b.show()
        mode = self.db.execute(
            "SELECT manga,spread FROM reading_modes WHERE path=?", (self.path,)
        ).fetchone() or (0, 0)
        self.manga.setChecked(bool(mode[0]))
        self.double.setChecked(bool(mode[1]))
        self.setWindowTitle(f"{self.catalog.display_name(book.path)} · B-Library")
        self.reload_marks(True)
        self.thumbs.clear()
        self.loaded_thumbs = set()
        if self.tb.isChecked():
            self.toggle_thumbs()
        row = self.db.execute("SELECT page FROM recent WHERE path=?", (self.path,)).fetchone()
        self.go(
            (
                bookmark_page
                if bookmark_page is not None
                else min(max(0, row[0]), book.count - 1) if row else 0
            ),
            bookmark_page is not None,
        )
        self.view.setFocus()

    def pages(self):
        if self.double.isChecked() and self.index:
            first = self.index - (self.index - 1) % 2
            return list(range(first, min(first + 2, self.book.count)))
        return [self.index]

    def go(self, index, bookmark=False):
        if not self.book or not 0 <= index < self.book.count:
            return
        self.index = index
        self.reset_scroll = True
        self.focus_page = bookmark
        pages = self.pages()
        rtl = self.manga.isChecked()
        first, last = pages[0], pages[-1]
        self.left.setText("‹ Siguiente" if rtl else "‹ Anterior")
        self.right.setText("Anterior ›" if rtl else "Siguiente ›")
        self.left.setEnabled(last + 1 < self.book.count if rtl else first > 0)
        self.right.setEnabled(first > 0 if rtl else last + 1 < self.book.count)
        finished = last + 1 == self.book.count
        self.following = self.catalog.next_volume(self.path) if finished else None
        self.next_tome.setVisible(bool(self.following))
        if self.following:
            self.next_tome.setToolTip(self.catalog.display_name(self.following))
        span = str(first + 1) if first == last else f"{first+1}–{last+1}"
        self.counter.setText(f"{span} / {self.book.count}")
        self.progress.setRange(0, self.book.count)
        self.progress.setValue(last + 1)
        self.progress.setInvertedAppearance(rtl)
        with self.db:
            self.db.execute(
                "UPDATE library_files SET read_state=MAX(read_state,?) WHERE path=?",
                (2 if finished else 1, self.path),
            )
            self.db.execute(
                "INSERT OR REPLACE INTO recent VALUES(?,?,strftime('%s','now'))", (self.path, index)
            )
        if self.tb.isChecked():
            self.thumbs.setCurrentRow(index)
            self.thumb_timer.start(10)
        self.update_mark_actions()
        self.draw_timer.start(10)

    def horizontal(self, direction):
        self.turn(-direction if self.manga.isChecked() else direction)

    def turn(self, direction):
        pages = self.pages()
        self.go(pages[-1] + 1 if direction > 0 else pages[0] - 1)

    def set_mode(self):
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO reading_modes VALUES(?,?,?)",
                (self.path, self.manga.isChecked(), self.double.isChecked()),
            )
        self.go(self.index)

    def draw(self):
        if not self.book:
            return
        pages = self.pages()
        if self.manga.isChecked():
            pages.reverse()
        vp = self.view.viewport().size()
        width = max(1, (vp.width() - 16 - 6 * (len(pages) - 1)) // len(pages))
        sizes = []
        for pos, w in enumerate(self.labels):
            if pos >= len(pages):
                w.hide()
                continue
            try:
                pm = pixmap(
                    self.book.render(
                        pages[pos], width, max(1, vp.height() - 16), self.fit.isChecked(), self.zoom
                    )
                )
                w.setPixmap(pm)
                size = pm.size()
            except Exception as exc:
                w.setText(f"No se pudo mostrar la página.\n{exc}")
                size = QSize(width, 120)
            w.setFixedSize(size)
            w.show()
            sizes.append(size)
        self.paper.setFixedSize(
            sum(z.width() for z in sizes) + 6 * (len(sizes) - 1), max(z.height() for z in sizes)
        )
        if self.reset_scroll:
            hbar = self.view.horizontalScrollBar()
            hbar.setValue(hbar.maximum() if self.manga.isChecked() else 0)
            if self.focus_page and len(pages) == 2:
                target = self.labels[pages.index(self.index)]
                self.pages_layout.activate()
                x = target.x()
                hbar.setValue(x + target.width() - vp.width() if self.manga.isChecked() else x)
            self.view.verticalScrollBar().setValue(0)
            self.reset_scroll = False

    def toggle_fit(self):
        self.fit.setText("Página entera" if self.fit.isChecked() else "Ajustar al ancho")
        self.zoom = 1.0
        self.magnify(1.0)

    def magnify(self, factor):
        self.zoom = max(0.25, min(4.0, self.zoom * factor))
        self.percent.setText(f"{self.zoom:.0%}")
        self.draw_timer.start(10)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "collection_header"):
            self.collection_header.set_compact(self.height() < 600)

    def eventFilter(self, obj, event):
        if self.book and obj in (self.view, self.view.viewport()):
            if event.type() == QEvent.Resize:
                self.draw_timer.start(35)
            elif event.type() == QEvent.Wheel and event.modifiers() & Qt.ControlModifier:
                self.magnify(1.25 if event.angleDelta().y() > 0 else 0.8)
                return True
            elif event.type() == QEvent.KeyPress and self.handle_key(event):
                return True
        return super().eventFilter(obj, event)

    def toggle_thumbs(self):
        self.thumbs.setVisible(self.tb.isChecked())
        if self.tb.isChecked():
            if not self.thumbs.count():
                for page in range(self.book.count):
                    item = QListWidgetItem(str(page + 1), self.thumbs)
                    item.setSizeHint(QSize(104, 100))
            self.thumbs.setCurrentRow(self.index)
            self.thumb_timer.start(10)

    def load_thumbnail(self):
        if not self.book or not self.tb.isChecked() or not self.thumbs.count():
            return
        first = max(0, self.thumbs.indexAt(self.thumbs.viewport().rect().topLeft()).row())
        visible = set(range(first, min(self.book.count, first + self.thumbs.height() // 100 + 3)))
        for page in self.loaded_thumbs - visible:
            self.thumbs.item(page).setIcon(QIcon())
        self.loaded_thumbs &= visible
        for page in sorted(visible - self.loaded_thumbs):
            self.loaded_thumbs.add(page)
            try:
                self.thumbs.item(page).setIcon(QIcon(pixmap(self.book.thumbnail(page))))
            except Exception:
                pass
            self.thumb_timer.start(8)
            break

    def reload_marks(self, reset=False):
        rows = self.db.execute(
            "SELECT path,page,name,tags FROM bookmarks WHERE path=? AND page<? ORDER BY page",
            (self.path, self.book.count),
        )
        self.marks.reload(rows, reset)

    def toggle_marks(self):
        self.side.setVisible(self.mb.isChecked())
        self.update_mark_actions()

    def update_mark_actions(self):
        if not self.mb.isChecked():
            return
        clear_layout(self.mark_actions)
        saved = {row[1] for row in self.marks.rows}
        pages = self.pages()
        if self.manga.isChecked():
            pages.reverse()
        for i, page in enumerate(pages):
            add = page not in saved
            text = f"{'Marcar' if add else 'Quitar'} pág. {page+1}"
            if len(pages) > 1:
                text += " · izq." if i == 0 else " · der."
            self.mark_actions.addWidget(button(text, lambda p=page, a=add: self.change_mark(p, a)))
        for i in range(self.marks.list.topLevelItemCount()):
            item = self.marks.list.topLevelItem(i)
            if item.data(0, Qt.UserRole)[1] == self.index:
                self.marks.list.setCurrentItem(item)
                break
        else:
            self.marks.list.clearSelection()

    def change_mark(self, page, add):
        if add:
            self.mark_dialog(self.path, page, "", "", True)
        else:
            with self.db:
                self.db.execute("DELETE FROM bookmarks WHERE path=? AND page=?", (self.path, page))
            self.reload_marks()
            self.update_mark_actions()

    def edit_mark(self):
        selected = self.marks.list.selectedItems()
        if self.book and self.mb.isChecked() and selected:
            page = selected[0].data(0, Qt.UserRole)[1]
            row = self.db.execute(
                "SELECT name,tags FROM bookmarks WHERE path=? AND page=?", (self.path, page)
            ).fetchone()
            if row:
                self.mark_dialog(self.path, page, *row, False)

    def mark_dialog(self, path, page, name, raw, add):
        dialog = QDialog(self)
        dialog.setWindowTitle("Guardar marcador" if add else "Editar marcador")
        form = QFormLayout(dialog)
        form.addRow(label(f"Página {page+1}", "section"))
        title, group = QLineEdit(name), QLineEdit(raw)
        title.setMinimumWidth(265)
        form.addRow("Nombre de la escena", title)
        form.addRow("Etiquetas (separadas por comas)", group)
        buttons = QDialogButtonBox()
        buttons.addButton("Guardar", QDialogButtonBox.AcceptRole)
        buttons.addButton("Cancelar", QDialogButtonBox.RejectRole)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() == QDialog.Accepted:
            values = (title.text().strip(), ", ".join(tags(group.text()).values()))
            with self.db:
                if add:
                    self.db.execute(
                        "INSERT OR IGNORE INTO bookmarks(path,page,name,tags) VALUES(?,?,?,?)",
                        (path, page, *values),
                    )
                else:
                    self.db.execute(
                        "UPDATE bookmarks SET name=?,tags=? WHERE path=? AND page=?",
                        (*values, path, page),
                    )
            if self.book:
                self.reload_marks()
                self.update_mark_actions()
            else:
                self.reload_scenes()

    def jump(self):
        if not self.book and self.tabs.currentWidget() is self.__dict__.get('pe'):
            self.pe.number.setFocus()
            self.pe.number.selectAll()
            return
        if self.book:
            value, ok = QInputDialog.getInt(
                self, "Ir a página", "Página", self.index + 1, 1, self.book.count
            )
            if ok:
                self.go(value - 1)

    def focus_search(self):
        if not self.book and self.tabs.currentWidget() is self.__dict__.get('pe'):
            self.pe.query.setFocus()
            self.pe.query.selectAll()
            return
        if not self.book and self.tabs.currentWidget() in (self.__dict__.get('ht'), self.__dict__.get('converter')):
            return
        if not self.book:
            if self.tabs.currentWidget() in (self.collection, self.favorites):
                query = self.tabs.currentWidget().title_query
                query.setFocus()
                query.selectAll()
                return
            target = self.search
        else:
            if not self.mb.isChecked():
                self.mb.click()
            target = self.marks
        target.query.setFocus()
        target.query.selectAll()

    def fullscreen(self):
        if self.book:
            full = self.isFullScreen()
            if full:
                self.showMaximized() if self.was_maximized else self.showNormal()
            else:
                self.was_maximized = self.isMaximized()
                self.showFullScreen()
            self.bar.setVisible(full)

    def handle_key(self, event):
        if (
            not self.book
            or QApplication.activeModalWidget()
            or isinstance(QApplication.focusWidget(), (QLineEdit, QComboBox))
        ):
            return False
        actions = {
            Qt.Key_Left: lambda: self.horizontal(-1),
            Qt.Key_Right: lambda: self.horizontal(1),
            Qt.Key_PageDown: lambda: self.turn(1),
            Qt.Key_PageUp: lambda: self.turn(-1),
            Qt.Key_Home: lambda: self.go(0),
            Qt.Key_End: lambda: self.go(self.book.count - 1),
            Qt.Key_B: self.mb.click,
            Qt.Key_D: self.double.click,
            Qt.Key_M: self.manga.click,
            Qt.Key_T: self.tb.click,
            Qt.Key_Escape: lambda: self.fullscreen() if self.isFullScreen() else None,
        }
        if event.key() in actions and not event.modifiers():
            actions[event.key()]()
            return True
        return False

    def keyPressEvent(self, event):
        if not self.handle_key(event):
            super().keyPressEvent(event)

    def dragEnterEvent(self, event):
        if self.tour is not None:
            event.ignore()
            return
        if event.mimeData().hasUrls() and any(u.isLocalFile() for u in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        if not self.book and self.tabs.currentWidget() is self.__dict__.get('converter'):
            self.converter.add_paths([u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()])
            event.acceptProposedAction()
            return
        for url in event.mimeData().urls():
            if url.isLocalFile():
                if not self.book and self.tabs.currentWidget() in (self.__dict__.get('ht'), self.__dict__.get('pe')):
                    self.tabs.currentWidget().open_document(url.toLocalFile())
                else:
                    self.open_book(url.toLocalFile())
                event.acceptProposedAction()
                break

    def closeEvent(self, event):
        editors = [self.__dict__[name] for name in ("ht", "pe") if name in self.__dict__]
        if any(not editor.may_leave() for editor in editors):
            event.ignore()
            return
        if self.tour is not None:
            self.tour.finish()
        for name in ("ht", "pe", "converter"):
            if name in self.__dict__:
                self.__dict__[name].release()
        self.collection.timer.stop()
        self.favorites.timer.stop()
        self.cover_timer.stop()
        self.cover_loader.close()
        self.draw_timer.stop()
        self.thumb_timer.stop()
        if self.book:
            self.book.close()
        self.db.close()
        super().closeEvent(event)


def set_native_window_icons(window):
    # WM_GETICON is used by Windows independently of the Qt application icon.
    kernel = ctypes.WinDLL("kernel32")
    user = ctypes.WinDLL("user32")
    kernel.GetModuleHandleW.restype = ctypes.c_void_p
    module = kernel.GetModuleHandleW(None)
    user.LoadImageW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint,
                                ctypes.c_int, ctypes.c_int, ctypes.c_uint]
    user.LoadImageW.restype = ctypes.c_void_p
    user.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
    hwnd = int(window.winId())
    for kind, width, height in ((0, 49, 50), (1, 11, 12)):
        # Resource 1 is the application's embedded icon group. LR_SHARED keeps
        # the handle valid for the lifetime of the process.
        icon = user.LoadImageW(module, 1, 1, user.GetSystemMetrics(width),
                               user.GetSystemMetrics(height), 0x8000)
        if icon:
            user.SendMessageW(hwnd, 0x0080, kind, icon)


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--cover-worker":
        from cover_worker import run

        return run(sys.argv[2])

    # Portable builds have separate branded executables. Let Explorer use the
    # executable's own shell identity and embedded icon, even after relocation.
    if sys.platform == "win32" and not getattr(sys, "frozen", False):
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "BeatNiz.BLibrary"
        )
    app = QApplication(sys.argv)
    app.setApplicationName("B-Library")
    from PySide6.QtCore import QSettings
    root = portable_root()
    settings = (QSettings(str(root / "Datos" / "ajustes.ini"), QSettings.IniFormat)
                if root else QSettings("BeatNiz", "B-Library"))
    apply_theme(app, settings.value("appearance/theme", "astro"))
    try:
        if sys.platform == "win32" and getattr(sys, "frozen", False):
            verify_executable_credit(sys.executable)
        arguments = app.arguments()[1:]
        path = arguments[0] if arguments else None
        document = path if path and Path(path).suffix.lower() in FORMATS else None
        window = Reader(document)
        window.setWindowIcon(app.windowIcon())
    except CreditError:
        QMessageBox.critical(None, "Crédito de autoría no válido",
                             "No se pudo verificar el crédito de BeatNiz. "
                             "Vuelve a abrir B-Library desde una copia original.")
        return 1
    except (OSError, sqlite3.Error) as exc:
        QMessageBox.critical(None, "No se pudo abrir la biblioteca",
                             f"Comprueba que la carpeta de datos permita escritura.\n\n{exc}")
        return 1
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        from win32com.propsys import propsys, pscon
        store = propsys.SHGetPropertyStoreForWindow(int(window.winId()))
        for key, value in (
            (pscon.PKEY_AppUserModel_RelaunchCommand, f'"{sys.executable}"'),
            (pscon.PKEY_AppUserModel_RelaunchDisplayNameResource, "B-Library"),
            (pscon.PKEY_AppUserModel_RelaunchIconResource, f"{sys.executable},0"),
            (pscon.PKEY_AppUserModel_ID, "BeatNiz.BLibrary.Portable.Astro"),
        ):
            store.SetValue(key, propsys.PROPVARIANTType(value))
        store.Commit()
    window.show()
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        set_native_window_icons(window)
    if path and not document:
        window.open_book(path)

    def offer_setup():
        from file_associations import configure_associations
        configure_associations(window, first_run=True)
        if not path:
            window.offer_tutorial()

    QTimer.singleShot(0, offer_setup)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
