from pathlib import Path
import sqlite3

from PySide6.QtCore import Qt, QSize, QSettings, QThread, Signal, QTimer
from PySide6.QtGui import QStandardItemModel, QStandardItem, QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QPushButton,
    QComboBox,
    QLabel,
    QTreeWidget,
    QTreeWidgetItem,
    QTreeView,
    QListView,
    QStackedWidget,
    QSplitter,
    QAbstractItemView,
    QFileDialog,
    QInputDialog,
    QMessageBox,
    QMenu,
    QDialog,
    QDialogButtonBox,
    QPlainTextEdit,
    QProgressDialog,
    QStyle,
    QHeaderView,
)

from books import Book
from catalog import Catalog, FORMATS, folder_name

VIEWS = ("Lista", "Detalles", "Íconos grandes", "Íconos medianos", "Íconos pequeños")
SIZES = (128, 80, 40)
SECTIONS = {"in_list": "Mi lista", "favorite": "Favoritos", "recent": "Recientes"}


class MoveJob(QThread):
    progress = Signal(int, str)

    def __init__(self, dbpath, shelf, destination, plan, parent):
        super().__init__(parent)
        self.args = shelf, destination, plan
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
            Catalog(db).centralize(*self.args, self.report)
        except (OSError, ValueError, sqlite3.Error) as exc:
            self.error = str(exc)
        finally:
            db.close()


class Collection(QWidget):
    opened = Signal(str)
    changed = Signal()

    def __init__(self, catalog):
        super().__init__()
        self.catalog = catalog
        self.job = None
        self.section = None
        self.group = ""
        self.settings = QSettings("BeatNiz", "B-Reader")
        self.cover_cache = {}
        layout = QVBoxLayout(self)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        self.new_shelf = QPushButton("Nueva carpeta…")
        self.new_shelf.clicked.connect(self.new_folder)
        bar.addWidget(self.new_shelf)
        self.manage = QPushButton("Gestionar")
        self.actions = QMenu(self.manage)
        self.actions.aboutToShow.connect(lambda: self.fill_actions(self.actions))
        self.manage.setMenu(self.actions)
        bar.addWidget(self.manage)
        bar.addStretch()
        self.view = QComboBox()
        self.view.addItems(VIEWS)
        self.view.setCurrentText(self.settings.value("catalog/view", "Detalles"))
        bar.addWidget(self.view)
        split = QSplitter()
        layout.addWidget(split, 1)
        self.tree = QTreeWidget()
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.folder_menu)
        self.tree.setHeaderLabel("Biblioteca")
        split.addWidget(self.tree)
        self.stack = QStackedWidget()
        split.addWidget(self.stack)
        split.setSizes([215, 680])
        self.details = QTreeView()
        self.details.setRootIsDecorated(False)
        self.icons = QListView()
        self.icons.setResizeMode(QListView.Adjust)
        self.icons.setMovement(QListView.Static)
        self.icons.setWordWrap(True)
        self.model = QStandardItemModel(self)
        for widget in (self.details, self.icons):
            widget.setModel(self.model)
            widget.setEditTriggers(QAbstractItemView.NoEditTriggers)
            widget.setSelectionMode(QAbstractItemView.ExtendedSelection)
            widget.setContextMenuPolicy(Qt.CustomContextMenu)
            widget.customContextMenuRequested.connect(
                lambda point, view=widget: self.file_menu(view, point)
            )
            widget.doubleClicked.connect(
                lambda idx: self.opened.emit(self.model.item(idx.row(), 0).data())
            )
            self.stack.addWidget(widget)
        self.status = QLabel()
        layout.addWidget(self.status)
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(self.load_cover)
        self.icons.verticalScrollBar().valueChanged.connect(lambda: self.timer.start(80))
        self.view.currentIndexChanged.connect(self.set_view)
        self.tree.currentItemChanged.connect(self.selected_folder)
        self.reload()
        self.set_view()

    def menu(self, parent):
        menu = QMenu(parent)
        menu.addAction("Importar archivos…", self.import_files)
        menu.addAction("Importar carpeta…", self.import_folder)
        menu.addSeparator()
        centralize = menu.addAction("Centralizar en…", self.centralize)
        menu.aboutToShow.connect(lambda: centralize.setEnabled(self.section is None))
        return menu

    def reload(self):
        self.tree.blockSignals(True)
        self.tree.clear()
        sections = {}
        for key, label in SECTIONS.items():
            item = QTreeWidgetItem(self.tree, [label])
            item.setData(0, Qt.UserRole + 1, key)
            sections[key] = item
        root = QTreeWidgetItem(self.tree, ["Biblioteca (raíz)"])
        root.setData(0, Qt.UserRole, "")
        nodes = {"": root}
        for shelf in self.catalog.shelves()[1:]:
            parent, _, leaf = shelf.rpartition("/")
            item = QTreeWidgetItem(nodes[parent], [leaf])
            item.setData(0, Qt.UserRole, shelf)
            nodes[shelf] = item
        self.tree.setCurrentItem(sections.get(self.section) or nodes.get(self.group, root))
        self.tree.expandAll()
        self.tree.blockSignals(False)
        self.selected_folder(self.tree.currentItem())

    def selected_folder(self, item, *_):
        if item is None:
            return
        self.section = item.data(0, Qt.UserRole + 1)
        self.group = item.data(0, Qt.UserRole) or ""
        self.new_shelf.setEnabled(self.section is None)
        self.model.clear()
        self.model.setHorizontalHeaderLabels(["Archivo", "Formato", "Ubicación en Windows"])
        if self.section == "recent":
            rows = [Path(p) for p, _ in self.catalog.recents()]
        else:
            paths = (
                self.catalog.members(self.section)
                if self.section
                else [p for p, group in self.catalog.files() if group == self.group]
            )
            rows = sorted(map(Path, paths), key=lambda p: p.name.casefold())
        icon = self.style().standardIcon(QStyle.SP_FileIcon)
        for path in rows:
            name = QStandardItem(icon, path.stem)
            name.setData(str(path))
            name.setToolTip(str(path))
            self.model.appendRow(
                [name, QStandardItem(path.suffix[1:].upper()), QStandardItem(str(path.parent))]
            )
        self.details.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.details.setColumnWidth(1, 75)
        self.details.setColumnWidth(2, 230)
        title = SECTIONS.get(self.section) or self.group or "Biblioteca"
        hints = {
            "in_list": "Selecciona títulos en una carpeta y usa Gestionar → Añadir a Mi lista.",
            "favorite": "Selecciona títulos en una carpeta y usa Gestionar → Añadir a Favoritos.",
            "recent": "Aquí aparecerán los libros que abras.",
        }
        self.status.setText(
            hints[self.section]
            if not rows and self.section
            else f"{title}   ·   {len(rows)} archivos"
        )
        self.timer.start(30)

    def set_view(self, *_):
        index = self.view.currentIndex()
        self.settings.setValue("catalog/view", self.view.currentText())
        self.stack.setCurrentWidget(self.details if index == 1 else self.icons)
        self.icons.setViewMode(QListView.IconMode if index >= 2 else QListView.ListMode)
        self.icons.setMovement(QListView.Static)
        size = SIZES[index - 2] if index >= 2 else 20
        self.icons.setIconSize(QSize(size, size))
        self.icons.setGridSize(QSize(size + 60, size + 54) if index >= 2 else QSize())
        self.timer.start(20)

    def load_cover(self):
        if self.view.currentIndex() < 2 or not self.isVisible():
            return
        area = self.icons.viewport().rect()
        for i in range(self.model.rowCount()):
            item = self.model.item(i)
            if item.data(Qt.UserRole + 2) or not self.icons.visualRect(item.index()).intersects(
                area
            ):
                continue
            item.setData(True, Qt.UserRole + 2)
            path = Path(item.data())
            try:
                key = (str(path), path.stat().st_mtime_ns)
                if key not in self.cover_cache:
                    book = Book(path)
                    try:
                        img = book.render(0, 128, 128, False, 1).convert("RGBA")
                        pm = QPixmap.fromImage(
                            QImage(
                                img.tobytes(),
                                img.width,
                                img.height,
                                img.width * 4,
                                QImage.Format_RGBA8888,
                            ).copy()
                        )
                    finally:
                        book.close()
                    if len(self.cover_cache) >= 80:
                        self.cover_cache.pop(next(iter(self.cover_cache)))
                    self.cover_cache[key] = QIcon(pm)
                item.setIcon(self.cover_cache[key])
            except Exception:
                pass
            self.timer.start(15)
            break

    def showEvent(self, event):
        super().showEvent(event)
        self.timer.start(50)

    def selected(self):
        sm = self.stack.currentWidget().selectionModel()
        return [
            self.model.item(row).data()
            for row in sorted({idx.row() for idx in sm.selectedIndexes()})
        ]

    def file_menu(self, view, point):
        index = view.indexAt(point)
        if not index.isValid():
            return
        if not view.selectionModel().isSelected(index):
            view.setCurrentIndex(index)
        menu = QMenu(self)
        self.fill_actions(menu)
        menu.exec(view.viewport().mapToGlobal(point))

    def fill_actions(self, menu):
        menu.clear()
        paths = self.selected()
        selected = set(paths)
        for flag in ("in_list", "favorite"):
            members = set(self.catalog.members(flag))
            for enabled, verb in ((True, "Añadir a"), (False, "Quitar de")):
                action = menu.addAction(f"{verb} {SECTIONS[flag]}")
                action.setEnabled(bool(selected - members if enabled else selected & members))
                action.triggered.connect(
                    lambda checked=False, f=flag, value=enabled: self.change_membership(
                        paths, f, value
                    )
                )
        menu.addSeparator()
        recent_paths = {p for p, _ in self.catalog.recents()}
        menu.addAction("Quitar de Recientes", lambda: self.remove_recent(paths)).setEnabled(
            bool(selected & recent_paths)
        )
        if self.section == "recent":
            menu.addAction("Vaciar recientes…", self.clear_recents).setEnabled(bool(recent_paths))
        menu.addSeparator()
        menu.addAction("Agrupar en…", self.group_files).setEnabled(bool(paths))
        menu.addAction("Quitar acceso de la biblioteca…", self.forget).setEnabled(bool(paths))

    def change_membership(self, paths, flag, enabled):
        self.catalog.set_membership(paths, flag, enabled)
        self.reload()
        action = "Se añadió la selección a" if enabled else "Se quitó la selección de"
        self.status.setText(f"{action} {SECTIONS[flag]}.")

    def remove_recent(self, paths):
        self.catalog.hide_recent(paths)
        self.changed.emit()

    def clear_recents(self):
        if (
            QMessageBox.question(
                self,
                "Vaciar recientes",
                "¿Quitar todas las lecturas de Recientes? Se conservará la página de cada libro.",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            == QMessageBox.Yes
        ):
            self.catalog.hide_recent()
            self.changed.emit()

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
        rename = menu.addAction("Renombrar carpeta…")
        remove = menu.addAction("Eliminar carpeta vacía")
        folders = self.catalog.shelves()
        remove.setEnabled(
            not any(g == old for _, g in self.catalog.files())
            and not any(s.startswith(old + "/") for s in folders)
        )
        action = menu.exec(self.tree.viewport().mapToGlobal(point))
        try:
            if action == rename:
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

    def group_files(self):
        paths = self.selected()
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
            self.section = None
            self.group = answer[1:]
            self.reload()

    def forget(self):
        paths = self.selected()
        if (
            paths
            and QMessageBox.question(
                self,
                "Quitar accesos",
                f"¿Quitar {len(paths)} accesos de la biblioteca? Los archivos y marcadores se conservan.",
            )
            == QMessageBox.Yes
        ):
            self.catalog.forget(paths)
            self.changed.emit()

    def import_files(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Importar accesos", "", "Libros (*.cbr *.cbz *.pdf)"
        )
        try:
            self.catalog.add(paths, self.group)
            if paths:
                self.section = None
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Importación", str(exc))
        self.reload()

    def import_folder(self):
        path = QFileDialog.getExistingDirectory(self, "Importar carpeta como accesos")
        if not path:
            return
        root = Path(path)
        try:
            known = {s.casefold(): s for s in self.catalog.shelves()}
            top = "/".join(filter(None, (self.group, folder_name(root.name))))
            with self.catalog.db:
                for directory, dirs, files in root.walk(on_error=self.raise_error):
                    dirs[:] = [
                        d
                        for d in dirs
                        if not (directory / d).is_symlink() and not (directory / d).is_junction()
                    ]
                    sub = directory.relative_to(root).parts
                    shelf = "/".join((top, *sub))
                    parent, _, leaf = shelf.rpartition("/")
                    shelf = known.setdefault(
                        shelf.casefold(),
                        "/".join(filter(None, (known.get(parent.casefold(), parent), leaf))),
                    )
                    self.catalog.db.execute("INSERT OR IGNORE INTO shelves VALUES(?)", (shelf,))
                    for name in files:
                        p = directory / name
                        if p.suffix.lower() in FORMATS and p.is_file() and not p.is_symlink():
                            self.catalog.db.execute(
                                "INSERT OR IGNORE INTO library_files(path,shelf) VALUES(?,?)",
                                (str(p.resolve()), shelf),
                            )
            self.section = None
            self.group = next(
                (s for s in self.catalog.shelves() if s.casefold() == top.casefold()), top
            )
        except (OSError, ValueError, sqlite3.Error) as exc:
            QMessageBox.warning(self, "Importación", str(exc))
        self.reload()

    @staticmethod
    def raise_error(exc):
        raise exc

    def centralize(self):
        scope = self.group
        dest = QFileDialog.getExistingDirectory(
            self, f"Centralizar {scope or 'toda la biblioteca'} en…"
        )
        if not dest:
            return
        try:
            plan = self.catalog.plan(scope, dest)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "No se puede centralizar", str(exc))
            return
        dirs, moves = plan
        dlg = QDialog(self)
        dlg.setWindowTitle("Confirmar centralización")
        dlg.resize(740, 430)
        layout = QVBoxLayout(dlg)
        layout.addWidget(QLabel(f"{scope or 'Toda la biblioteca'} · {len(moves)} archivos a mover"))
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
        self.job = MoveJob(path, scope, dest, plan, self)
        progress = QProgressDialog("Preparando archivos…", "Detener", 0, max(1, len(moves)), self)
        progress.setWindowTitle("Centralizar biblioteca")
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
            QMessageBox.warning(self, "Centralización interrumpida", text + "\n" + error)
        else:
            QMessageBox.information(self, "Centralización completada", text)
