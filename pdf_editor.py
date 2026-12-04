"""PE · Dedicated PDF reader and annotation workspace."""

from contextlib import closing
from pathlib import Path
from tempfile import TemporaryFile
import ctypes

import pypdfium2 as pdfium
import pypdfium2.raw as raw
from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QDrag, QIcon, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtPrintSupport import QPrintDialog, QPrinter
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from pdf_document import (
    add_annotation,
    annotations,
    find_on_page,
    page_range,
    render_page,
    save_copy,
)
from theme import SearchField, glyph


from pdf_fields import FieldsDialog, fields, fill_fields, text_boxes, write_box


class PdfCanvas(QLabel):
    box_changed = Signal(object, object, bool)
    field_clicked = Signal(int)
    picked = Signal(object)

    def __init__(self):
        super().__init__()
        self.mapping = None
        self.boxes = []
        self.start = self.end = None
        self.mode = "Seleccionar"
        self.entries = []
        self.target = None
        self.gesture = ""
        self.setMouseTracking(True)
        self.setCursor(Qt.CrossCursor)

    def screen_rect(self, bounds):
        l, b, r, t = bounds
        return QRect(
            QPoint(*self.mapping.to_bitmap(l, t)), QPoint(*self.mapping.to_bitmap(r, b))
        ).normalized()

    def hit(self, pos):
        for key, bounds in reversed(self.entries):
            rect = self.screen_rect(bounds)
            if rect.adjusted(-3, -3, 3, 3).contains(pos):
                return key, rect
        return None, None

    def draft_rect(self):
        if self.gesture == "move":
            rect = self.original.translated(self.end - self.start)
            rect.moveLeft(max(0, min(self.width() - rect.width(), rect.left())))
            rect.moveTop(max(0, min(self.height() - rect.height(), rect.top())))
            return rect
        if self.gesture == "resize":
            rect = QRect(self.original)
            rect.setRight(max(rect.left() + 6, self.end.x()))
            rect.setBottom(max(rect.top() + 6, self.end.y()))
            return rect.intersected(self.rect())
        return QRect(self.start, self.end).normalized().intersected(self.rect())

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.mapping:
            return
        p = QPainter(self)
        p.setPen(QPen(QColor("#a66314"), 1))
        p.setBrush(QColor(255, 184, 61, 105))
        for l, b, r, t in self.boxes:
            x, y = self.mapping.to_bitmap(l, t)
            x2, y2 = self.mapping.to_bitmap(r, b)
            p.drawRect(QRect(QPoint(x, y), QPoint(x2, y2)).normalized())
        if self.mode in ("Caja de texto", "Formulario"):
            p.setPen(QPen(QColor("#48aca8"), 1, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            for _, bounds in self.entries:
                rect = self.screen_rect(bounds)
                p.drawRect(rect)
                if self.mode == "Caja de texto":
                    p.fillRect(
                        QRect(rect.bottomRight() - QPoint(6, 6), QSize(7, 7)),
                        QColor("#48aca8"),
                    )
        if self.start is not None:
            p.setBrush(QColor(86, 154, 226, 75))
            p.drawRect(self.draft_rect())
        p.end()

    def mousePressEvent(self, event):
        if self.mapping and event.button() == Qt.LeftButton:
            pos = event.position().toPoint()
            self.target, self.original = self.hit(pos)
            if self.mode == "Formulario":
                if self.target is not None:
                    self.field_clicked.emit(self.target)
                return
            self.gesture = ""
            if self.mode == "Caja de texto" and self.original is not None:
                self.gesture = (
                    "resize"
                    if (pos - self.original.bottomRight()).manhattanLength() <= 14
                    else "move"
                )
            self.start = self.end = pos
            self.update()

    def mouseMoveEvent(self, event):
        if (
            self.start is None
            and self.mapping
            and self.mode in ("Caja de texto", "Formulario")
        ):
            pos = event.position().toPoint()
            _, rect = self.hit(pos)
            cursor = Qt.CrossCursor
            if rect is not None:
                if self.mode == "Formulario":
                    cursor = Qt.PointingHandCursor
                elif (pos - rect.bottomRight()).manhattanLength() <= 14:
                    cursor = Qt.SizeFDiagCursor
                else:
                    cursor = Qt.SizeAllCursor
            self.setCursor(cursor)
        if self.start is not None:
            self.end = event.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, event):
        if self.start is None or not self.mapping or event.button() != Qt.LeftButton:
            return
        pos = event.position().toPoint()
        if self.mode == "Caja de texto":
            self.end = pos
            rect = self.draft_rect()
            click = (self.start - pos).manhattanLength() < 4
            if click and self.target is None:
                rect = QRect(pos, QSize(min(180, self.width()), min(48, self.height())))
                rect.moveRight(min(rect.right(), self.width() - 1))
                rect.moveBottom(min(rect.bottom(), self.height() - 1))
            self.start = self.end = None
            self.update()
            if rect.width() >= 5 and rect.height() >= 5:
                x, y = self.mapping.to_page(rect.left(), rect.top())
                u, v = self.mapping.to_page(rect.right(), rect.bottom())
                self.box_changed.emit(
                    self.target, (min(x, u), min(y, v), max(x, u), max(y, v)), click
                )
            return
        if self.mode == "Nota":
            # Use a page-sized icon independent of zoom, even on rotated pages.
            x, y = self.mapping.to_page(pos.x(), pos.y())
            l, b, r, t = self.mapping.page.get_bbox()
            width, height = min(18, r - l), min(18, t - b)
            x = max(l, min(x, r - width))
            y = max(b + height, min(y, t))
            bounds = (x, y - height, x + width, y)
        else:
            rect = QRect(self.start, pos).normalized().intersected(self.rect())
            bounds = None
            if rect.width() >= 3 and rect.height() >= 3:
                x, y = self.mapping.to_page(rect.left(), rect.top())
                x2, y2 = self.mapping.to_page(rect.right(), rect.bottom())
                bounds = (min(x, x2), min(y, y2), max(x, x2), max(y, y2))
        self.start = self.end = None
        self.update()
        if bounds:
            self.picked.emit(bounds)


def button(text, fn):
    control = QPushButton(text)
    control.clicked.connect(lambda: fn())
    return control


class PageOrganizer(QListWidget):
    dropped = Signal(int)

    def __init__(self):
        super().__init__()
        self.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.setDragDropMode(QListWidget.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setToolTip("Ctrl o Mayús para seleccionar varias páginas. Arrastra para reordenarlas.")

    def startDrag(self, actions):
        drag = QDrag(self)
        drag.setMimeData(self.model().mimeData(self.selectedIndexes()))
        drag.exec(Qt.MoveAction)

    def dropEvent(self, event):
        if event.source() is not self:
            event.ignore()
            return
        point = event.position().toPoint()
        item = self.itemAt(point)
        boundary = self.count() if item is None else self.row(item) + int(
            point.y() > self.visualItemRect(item).center().y()
        )
        event.acceptProposedAction()
        self.dropped.emit(boundary)


class PdfEditor(QWidget):
    def __init__(self):
        super().__init__()
        self.doc = self.page = self.path = self.password = None
        self.history_source = None
        self.undo_stack = []
        self.redo_stack = []
        self.revision = self.saved_revision = object()
        self.index = 0
        self.dirty = False
        self.hits = []
        self.hit = -1
        self.search_page = 0
        self.selected_text = ""
        self.setObjectName("pdfWorkspace")
        layout = QVBoxLayout(self)
        header = QFrame()
        header.setObjectName("pdfHeader")
        line = QHBoxLayout(header)
        title = QLabel("PDF Editor")
        title.setObjectName("pdfTitle")
        line.addWidget(title)
        self.filename = QLabel()
        self.filename.setTextFormat(Qt.PlainText)
        self.filename.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        line.addWidget(self.filename, 1)
        self.open_button = button("Abrir PDF…", self.pick)
        line.addWidget(self.open_button)
        self.save_button = button("Guardar copia…", self.save)
        line.addWidget(self.save_button)
        self.more = QPushButton("Documento")
        menu = QMenu(self.more)
        self.undo_action = menu.addAction("Deshacer", lambda: self.travel(self.undo_stack, self.redo_stack))
        self.redo_action = menu.addAction("Rehacer", lambda: self.travel(self.redo_stack, self.undo_stack))
        for action, keys in ((self.undo_action, ["Ctrl+Z"]), (self.redo_action, ["Ctrl+Y", "Ctrl+Shift+Z"])):
            action.setShortcuts([QKeySequence(key) for key in keys])
            action.setShortcutContext(Qt.WidgetWithChildrenShortcut)
            self.addAction(action)
        menu.addSeparator()
        for label, fn in (
            ("Rellenar formulario de esta página…", self.edit_fields),
            ("Girar 90°", self.rotate),
            ("Recortar o dividir páginas…", self.crop_or_split),
            ("Reconocer texto (OCR)…", self.ocr),
            ("Mover página…", self.move),
            ("Insertar páginas de otro PDF…", self.insert_pages),
            ("Insertar página en blanco", self.insert_blank),
            ("Exportar páginas…", self.export_pages),
            ("Eliminar página…", self.delete_page),
            ("Imprimir…", self.print_dialog),
            ("Cerrar PDF", self.close_document),
        ):
            menu.addAction(label, fn)
        self.more.setMenu(menu)
        line.addWidget(self.more)
        layout.addWidget(header)
        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)
        empty = QFrame()
        empty.setObjectName("pdfDesk")
        welcome = QVBoxLayout(empty)
        welcome.addStretch()
        icon = QLabel()
        icon.setPixmap(glyph("details", "active").pixmap(60, 60))
        welcome.addWidget(icon, 0, Qt.AlignHCenter)
        heading = QLabel("Leer y anotar un PDF")
        heading.setObjectName("section")
        welcome.addWidget(heading, 0, Qt.AlignHCenter)
        note = QLabel("Busca pasajes, resalta fragmentos y añade notas a tus páginas.")
        note.setWordWrap(True)
        note.setAlignment(Qt.AlignCenter)
        welcome.addWidget(note)
        self.start_button = button("Abrir documento PDF…", self.pick)
        self.start_button.setObjectName("primary")
        welcome.addWidget(self.start_button, 0, Qt.AlignHCenter)
        welcome.addStretch()
        self.stack.addWidget(empty)
        work = QWidget()
        body = QVBoxLayout(work)
        body.setContentsMargins(0, 0, 0, 0)
        self.stack.addWidget(work)
        tools = QHBoxLayout()
        body.addLayout(tools)
        self.query = SearchField("Buscar en el PDF…")
        self.query.setAccessibleName("Buscar texto en todo el PDF")
        tools.addWidget(self.query, 1)
        self.matches = QLabel()
        tools.addWidget(self.matches)
        self.prev_hit = button("‹", lambda: self.select_hit(-1))
        self.next_hit = button("›", lambda: self.select_hit(1))
        for control, name in (
            (self.prev_hit, "Coincidencia anterior"),
            (self.next_hit, "Coincidencia siguiente"),
        ):
            control.setFixedWidth(32)
            control.setAccessibleName(name)
            control.setToolTip(name)
            tools.addWidget(control)
        self.mode = QComboBox()
        self.mode.addItems(["Seleccionar", "Resaltar", "Nota", "Caja de texto", "Formulario"])
        self.mode.setAccessibleName("Herramienta de página")
        tools.addWidget(self.mode)
        self.copy = button("Copiar", self.copy_text)
        tools.addWidget(self.copy)
        self.notes_button = button("Anotaciones…", self.list_notes)
        tools.addWidget(self.notes_button)
        split = QSplitter()
        self.thumbs = PageOrganizer()
        self.thumbs.dropped.connect(self.drop_pages)
        self.thumbs.setIconSize(QSize(70, 86))
        self.thumbs.setAccessibleName("Miniaturas de páginas")
        self.thumbs.setMinimumWidth(84)
        self.thumbs.setUniformItemSizes(True)
        self.sidebar = QTabWidget()
        self.sidebar.setMaximumWidth(275)
        self.sidebar.addTab(self.thumbs, "Páginas")
        self.thumbs.itemSelectionChanged.connect(self.selection_changed)
        self.thumbs.setContextMenuPolicy(Qt.CustomContextMenu)
        self.thumbs.customContextMenuRequested.connect(self.page_menu)
        self.outline = QTreeWidget()
        self.outline.setHeaderHidden(True)
        self.outline.setIndentation(12)
        self.outline.setAccessibleName("Índice del PDF")
        self.outline.currentItemChanged.connect(self.follow_outline)
        self.sidebar.addTab(self.outline, "Índice")
        split.addWidget(self.sidebar)
        self.scroll = QScrollArea()
        self.scroll.setAlignment(Qt.AlignCenter)
        self.canvas = PdfCanvas()
        self.scroll.setWidget(self.canvas)
        split.addWidget(self.scroll)
        split.setStretchFactor(1, 1)
        split.setSizes([174, 750])
        body.addWidget(split, 1)
        foot = QHBoxLayout()
        body.addLayout(foot)
        self.back = button("‹", lambda: self.goto(self.index - 1))
        self.forward = button("›", lambda: self.goto(self.index + 1))
        for control, title in ((self.back, "Página anterior"), (self.forward, "Página siguiente")):
            control.setFixedWidth(32)
            control.setAccessibleName(title)
            control.setToolTip(title)
        foot.addWidget(self.back)
        self.number = QSpinBox()
        self.number.setKeyboardTracking(False)
        self.number.setAccessibleName("Página")
        foot.addWidget(self.number)
        foot.addWidget(self.forward)
        self.status = QLabel()
        self.status.setWordWrap(True)
        foot.addWidget(self.status, 1)
        self.zoom = QComboBox()
        self.zoom.addItems(
            ["Página entera", "Ajustar al ancho", "50 %", "100 %", "150 %", "200 %", "300 %"]
        )
        self.zoom.setAccessibleName("Zoom")
        foot.addWidget(self.zoom)
        self.draw_timer = QTimer(self, singleShot=True)
        self.draw_timer.timeout.connect(self.draw)
        self.scroll.viewport().installEventFilter(self)
        self.thumb_timer = QTimer(self, singleShot=True)
        self.thumb_timer.timeout.connect(self.paint_thumbnail)
        self.search_timer = QTimer(self, singleShot=True)
        self.search_timer.timeout.connect(self.scan)
        self.number.valueChanged.connect(lambda n: self.goto(n - 1))
        self.thumbs.currentRowChanged.connect(self.goto)
        self.thumbs.verticalScrollBar().valueChanged.connect(lambda: self.thumb_timer.start(20))
        self.zoom.currentIndexChanged.connect(self.draw)
        self.mode.currentTextChanged.connect(self.set_mode)
        self.query.textChanged.connect(self.restart_search)
        self.query.returnPressed.connect(lambda: self.select_hit(1))
        self.canvas.picked.connect(self.mark_area)
        self.canvas.box_changed.connect(self.edit_box)
        self.canvas.field_clicked.connect(self.edit_fields)
        for key, fn in (
            ("Ctrl+C", self.copy_text),
            ("Ctrl+P", self.print_dialog),
            ("Ctrl+Shift+S", self.save),
            ("PgDown", lambda: self.goto(self.index + 1)),
            ("PgUp", lambda: self.goto(self.index - 1)),
        ):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.setContext(Qt.WidgetWithChildrenShortcut)
            shortcut.activated.connect(fn)
        self.update_header()

    def update_header(self):
        self.undo_action.setEnabled(bool(self.undo_stack))
        self.redo_action.setEnabled(bool(self.redo_stack))
        loaded = self.doc is not None
        for control in (self.open_button, self.save_button, self.more):
            control.setVisible(loaded)
        self.stack.setCurrentIndex(int(loaded))
        self.filename.setText((self.path.name + ("  •" if self.dirty else "")) if loaded else "")
        self.filename.setToolTip(str(self.path) if loaded else "")

    def pick(self):
        path, _ = QFileDialog.getOpenFileName(self, "Abrir en PDF Editor", "", "PDF (*.pdf)")
        if path:
            self.open_document(path)

    def read_document(self, path):
        try:
            return pdfium.PdfDocument(path), None
        except pdfium.PdfiumError as exc:
            if exc.err_code != raw.FPDF_ERR_PASSWORD:
                raise
        password, ok = QInputDialog.getText(self, "PDF protegido", "Contraseña", QLineEdit.Password)
        if not ok:
            return None, None
        return pdfium.PdfDocument(path, password=password), password

    def open_document(self, path):
        if not self.may_leave():
            return False
        candidate = None
        password = None
        try:
            candidate, password = self.read_document(path)
            if candidate is None:
                return False
            if not len(candidate):
                raise ValueError("El PDF no tiene páginas.")
            candidate.init_forms()
            with closing(candidate[0]) as page:
                render_page(page, 0.2)
        except Exception as exc:
            if candidate is not None:
                candidate.close()
            QMessageBox.warning(self, "No se pudo abrir el PDF", str(exc))
            return False
        self.release()
        self.doc, self.path, self.password = candidate, Path(path).resolve(), password
        self.permissions = raw.FPDF_GetDocPermissions(candidate)
        self.query.clear()
        self.mode.setCurrentIndex(0)
        self.zoom.setCurrentIndex(0)
        self.update_header()
        self.rebuild_pages(0)
        return True

    def rebuild_pages(self, index):
        self.thumbs.blockSignals(True)
        self.thumbs.clear()
        for i in range(len(self.doc)):
            item = QListWidgetItem(str(i + 1), self.thumbs)
            item.setSizeHint(QSize(92, 90))
        self.thumbs.blockSignals(False)
        self.outline.clear()
        parents = [self.outline.invisibleRootItem()]
        for mark in self.doc.get_toc():
            parents = parents[: mark.level + 1]
            item = QTreeWidgetItem(parents[-1], [mark.get_title()])
            dest = mark.get_dest()
            item.setData(0, Qt.UserRole, dest.get_index() if dest else None)
            parents.append(item)
        has_outline = bool(self.outline.topLevelItemCount())
        self.sidebar.setTabEnabled(1, has_outline)
        if not has_outline:
            self.sidebar.setCurrentIndex(0)
        self.goto(index)
        self.restart_search()

    def follow_outline(self, item, _previous):
        if item is not None and item.data(0, Qt.UserRole) is not None:
            self.goto(item.data(0, Qt.UserRole))

    def clear_page(self):
        self.canvas.mapping = None
        self.canvas.boxes = []
        self.canvas.start = None
        if self.page is not None:
            self.page.close()
            self.page = None

    def goto(self, index):
        if self.doc is None or not 0 <= index < len(self.doc):
            return
        if self.page is None or self.index != index:
            self.clear_page()
            try:
                self.page = self.doc[index]
            except Exception as exc:
                self.canvas.clear()
                self.status.setText(str(exc))
                return
            self.index = index
            self.scroll.verticalScrollBar().setValue(0)
        self.number.blockSignals(True)
        self.number.setRange(1, len(self.doc))
        self.number.setSuffix(f" / {len(self.doc)}")
        self.number.setValue(index + 1)
        self.number.blockSignals(False)
        self.thumbs.blockSignals(True)
        if self.thumbs.currentRow() != index or not self.thumbs.selectedItems():
            self.thumbs.setCurrentRow(index)
        self.thumbs.blockSignals(False)
        self.selection_changed()
        self.back.setEnabled(index > 0)
        self.forward.setEnabled(index + 1 < len(self.doc))
        self.set_mode(self.mode.currentText())
        self.draw()
        self.thumb_timer.start(1)

    def set_mode(self, mode):
        self.canvas.setCursor(Qt.CrossCursor)
        self.canvas.mode = mode
        self.canvas.start = self.canvas.end = None
        self.canvas.entries = []
        if self.page is not None and mode == "Caja de texto":
            self.canvas.entries = [(i,rect) for i,rect,_ in text_boxes(self.page)]
        elif self.page is not None and mode == "Formulario":
            self.canvas.entries = [(f.index,f.rect) for f in fields(self.page,self.doc.formenv)]
        self.canvas.boxes = []
        self.selected_text = ""
        self.copy.setEnabled(False)
        self.canvas.update()
        self.status.setText(
            {
                "Seleccionar": "Arrastra sobre el texto para copiarlo.",
                "Resaltar": "Arrastra sobre el fragmento que quieras resaltar.",
                "Caja de texto": "Clic para escribir o editar. Arrastra la caja para moverla o su esquina para cambiar el tamaño.",
                "Formulario": "Haz clic en un campo para rellenar el formulario de esta página.",
                "Nota": "Haz clic donde quieras colocar la nota.",
            }[mode]
        )

    def draw(self):
        if self.page is None:
            return
        try:
            w, h = self.page.get_size()
            vp = self.scroll.viewport().size()
            widths = max(20, vp.width() - 12) / w
            z = self.zoom.currentIndex()
            scale = (
                min(widths, max(20, vp.height() - 12) / h)
                if z == 0
                else widths if z == 1 else (0.5, 1, 1.5, 2, 3)[z - 2] * 96 / 72
            )
            image, mapping = render_page(self.page, scale)
            self.canvas.mapping = mapping
            self.canvas.setPixmap(QPixmap.fromImage(image))
            self.canvas.setFixedSize(image.size())
        except Exception as exc:
            self.canvas.mapping = None
            self.canvas.clear()
            self.status.setText(str(exc))

    def eventFilter(self, obj, event):
        if (
            obj is self.scroll.viewport()
            and event.type() == QEvent.Resize
            and self.zoom.currentIndex() < 2
        ):
            self.draw_timer.start(40)
        return super().eventFilter(obj, event)

    def showEvent(self, event):
        super().showEvent(event)
        self.draw_timer.start(0)
        self.thumb_timer.start(1)
        if self.query.text().strip() and self.doc is not None and self.search_page < len(self.doc):
            self.search_timer.start(5)

    def paint_thumbnail(self):
        if self.doc is None or not self.isVisible():
            return
        row = self.thumbs.indexAt(QPoint(3, 3)).row()
        for i in range(
            max(row, 0), min(len(self.doc), max(row, 0) + self.thumbs.height() // 90 + 3)
        ):
            item = self.thumbs.item(i)
            if item.data(Qt.UserRole):
                continue
            item.setData(Qt.UserRole, True)
            try:
                with closing(self.doc[i]) as page:
                    w, h = page.get_size()
                    image, _ = render_page(page, min(70 / w, 86 / h))
                item.setIcon(QIcon(QPixmap.fromImage(image)))
            except Exception:
                item.setToolTip("Miniatura no disponible")
            self.thumb_timer.start(5)
            break

    def restart_search(self):
        self.search_timer.stop()
        self.search_page = 0
        self.hits = []
        self.hit = -1
        self.canvas.boxes = []
        self.canvas.update()
        active = bool(self.doc is not None and self.query.text().strip())
        self.matches.setText("Buscando…" if active else "")
        self.prev_hit.setEnabled(False)
        self.next_hit.setEnabled(False)
        if active:
            self.search_timer.start(180)

    def scan(self):
        if self.doc is None or not self.isVisible():
            return
        if QApplication.activeModalWidget():
            self.search_timer.start(100)
            return
        query = self.query.text().strip()
        if not query or self.search_page >= len(self.doc):
            return
        i = self.search_page
        try:
            with closing(self.doc[i]) as page:
                self.hits.extend((i, boxes) for boxes in find_on_page(page, query))
        except Exception as exc:
            self.matches.setText(f"Error en pág. {i+1}")
            self.matches.setToolTip(str(exc))
            return
        self.search_page += 1
        if self.hit < 0 and self.hits:
            self.select_hit(1)
        more = self.search_page < len(self.doc)
        if self.hits:
            self.matches.setText(f"{self.hit+1} / {len(self.hits)}" + ("…" if more else ""))
        elif not more:
            self.matches.setText("Sin coincidencias")
        if more:
            self.search_timer.start(1)

    def select_hit(self, step):
        if not self.hits:
            return
        self.hit = (self.hit + step) % len(self.hits)
        index, boxes = self.hits[self.hit]
        self.goto(index)
        self.canvas.boxes = boxes
        self.canvas.update()
        if self.canvas.mapping:
            l, b, r, t = boxes[0]
            x, y = self.canvas.mapping.to_bitmap((l + r) / 2, (b + t) / 2)
            self.scroll.ensureVisible(x, y)
        self.matches.setText(f"{self.hit+1} / {len(self.hits)}")
        self.prev_hit.setEnabled(True)
        self.next_hit.setEnabled(True)

    def allowed(self, bit):
        if self.permissions & (1 << bit):
            return True
        QMessageBox.information(self, "PDF protegido", "El documento restringe esta operación.")
        return False

    def edit_box(self, index, rect, click):
        if self.page is None or not self.allowed(5):
            return
        existing = {i: (bounds, text) for i, bounds, text in text_boxes(self.page)}
        text = existing[index][1] if index is not None else ""
        if index is None or click:
            text, ok = QInputDialog.getMultiLineText(
                self, "Caja de texto", "Texto de la caja", text
            )
            if not ok:
                return
            if index is not None:
                rect = existing[index][0]
        if index is not None and existing[index] == (rect, text):
            return
        if not text.strip() and index is None:
            return

        def change():
            with closing(self.doc[self.index]) as page:
                if text.strip():
                    write_box(page, index, rect, text)
                elif not raw.FPDFPage_RemoveAnnot(page, index):
                    raise ValueError("No se pudo quitar la caja.")

        self.apply_edit(change, self.index)

    def edit_fields(self, focus=None):
        if self.page is None or not (self.permissions & 32 or self.allowed(8)):
            return
        items = fields(self.page, self.doc.formenv)
        if not items:
            QMessageBox.information(
                self, "Formulario", "Esta página no tiene campos AcroForm editables."
            )
            return
        dialog = FieldsDialog(items, focus, self)
        if dialog.exec() == QDialog.Accepted and (changes := dialog.changes()):

            def change():
                with closing(self.doc[self.index]) as page:
                    fill_fields(page, self.doc.formenv, changes)

            self.apply_edit(change, self.index)
        dialog.deleteLater()

    def mark_area(self, bounds):
        if self.page is None:
            return
        try:
            mode = self.canvas.mode
            if mode == "Seleccionar":
                if not self.allowed(4):
                    return
                with closing(self.page.get_textpage()) as text:
                    self.selected_text = text.get_text_bounded(*bounds).strip()
                self.canvas.boxes = [bounds]
                self.canvas.update()
                self.copy.setEnabled(bool(self.selected_text))
                self.status.setText(
                    "Texto seleccionado."
                    if self.selected_text
                    else "Sin texto seleccionable en esta área."
                )
                return
            if not self.allowed(5):
                return
            note = None
            if mode == "Nota":
                note, ok = QInputDialog.getMultiLineText(self, "Añadir nota", "Comentario")
                if not ok or not note.strip():
                    return
            def change():
                with closing(self.doc[self.index]) as page:
                    add_annotation(page, bounds, note)
            self.apply_edit(change, self.index)
        except Exception as exc:
            QMessageBox.warning(self, "Edición del PDF", str(exc))

    def copy_text(self):
        if self.query.hasFocus():
            self.query.copy()
        elif self.selected_text:
            QApplication.clipboard().setText(self.selected_text)

    def list_notes(self):
        if self.page is None:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Anotaciones · Página {self.index+1}")
        layout = QVBoxLayout(dialog)
        items = QListWidget()
        items.setWordWrap(True)
        for i, description in annotations(self.page):
            row = QListWidgetItem(description, items)
            row.setData(Qt.UserRole, i)
        if not items.count():
            layout.addWidget(QLabel("Esta página no tiene notas ni resaltados."))
        layout.addWidget(items)
        buttons = QDialogButtonBox()
        remove = buttons.addButton("Quitar seleccionada", QDialogButtonBox.ActionRole)
        remove.setEnabled(False)
        items.currentRowChanged.connect(
            lambda i: remove.setEnabled(i >= 0 and bool(self.permissions & 32))
        )

        def delete():
            annot = items.currentItem().data(Qt.UserRole)
            def change():
                with closing(self.doc[self.index]) as page:
                    if not raw.FPDFPage_RemoveAnnot(page, annot):
                        raise ValueError("No se pudo quitar la anotación.")
            if self.apply_edit(change, self.index):
                dialog.accept()

        remove.clicked.connect(delete)
        buttons.addButton("Cerrar", QDialogButtonBox.RejectRole)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()
        dialog.deleteLater()

    def selection_changed(self):
        count = len(self.thumbs.selectedItems())
        self.sidebar.setTabText(0, f"Páginas ({count})" if count > 1 else "Páginas")

    def page_menu(self, point):
        item = self.thumbs.itemAt(point)
        if item is None:
            return
        if not item.isSelected():
            self.thumbs.setCurrentItem(item)
        menu = QMenu(self)
        for title, fn in (("Girar selección 90°", self.rotate), ("Mover selección…", self.move),
                          ("Recortar o dividir páginas…", self.crop_or_split),
                          ("Exportar selección…", self.export_pages), ("Eliminar selección…", self.delete_page)):
            menu.addAction(title, fn)
        menu.exec(self.thumbs.viewport().mapToGlobal(point))

    def selected_pages(self):
        return sorted(self.thumbs.row(item) for item in self.thumbs.selectedItems()) or [self.index]

    def snapshot(self):
        stream = TemporaryFile()
        try:
            self.doc.save(stream)
            stream.seek(0)
            return stream, self.index, self.revision
        except Exception:
            stream.close()
            raise

    def restore(self, state):
        stream, index, revision = state
        stream.seek(0)
        replacement = pdfium.PdfDocument(stream, password=self.password)
        try:
            replacement.init_forms()
        except Exception:
            replacement.close()
            raise
        self.clear_page()
        self.doc.close()
        if self.history_source is not None:
            self.history_source.close()
        self.history_source = stream
        self.doc = replacement
        self.revision = revision
        self.dirty = revision is not self.saved_revision
        self.rebuild_pages(index)
        self.update_header()

    def travel(self, source, destination):
        if not source:
            return
        current = None
        try:
            current = self.snapshot()
            self.restore(source[-1])
        except Exception as exc:
            if current:
                current[0].close()
            QMessageBox.warning(self, "Historial del PDF", str(exc))
            return
        source.pop()
        destination.append(current)
        self.update_header()

    def apply_edit(self, change, index):
        try:
            before = self.snapshot()
        except Exception as exc:
            QMessageBox.warning(self, "Historial del PDF", str(exc))
            return False
        self.clear_page()
        try:
            change()
        except Exception as exc:
            self.restore(before)
            QMessageBox.warning(self, "Edición del PDF", str(exc))
            return False
        for state in self.redo_stack:
            state[0].close()
        self.redo_stack.clear()
        self.undo_stack.append(before)
        if len(self.undo_stack) > 12:
            self.undo_stack.pop(0)[0].close()
        self.revision = object()
        self.dirty = True
        self.rebuild_pages(index)
        self.update_header()
        return True

    def ocr(self):
        if self.page is None or not self.allowed(3):
            return
        from shutil import copyfileobj
        from tempfile import TemporaryDirectory
        from pdf_ocr import OcrOptions, OcrProgress
        from pdf_ocr_worker import languages

        try:
            installed = languages()
            if not installed:
                raise ValueError("Instala el reconocimiento óptico de caracteres de un idioma en los ajustes de idioma de Windows.")
            options = OcrOptions(installed, self.selected_pages(), len(self.doc), self)
            if options.exec() != QDialog.Accepted:
                return
            with TemporaryDirectory(prefix="b-library-ocr-") as directory:
                folder = Path(directory)
                self.doc.save(folder / "source.pdf")
                progress = OcrProgress(dict(folder=directory, pages=list(options.pages()),
                                            language=options.language.currentData(), password=self.password), self)
                try:
                    if progress.exec() != QDialog.Accepted:
                        if progress.error and not progress.cancelled:
                            raise ValueError(progress.error)
                        self.status.setText("OCR cancelado.")
                        return
                    result = progress.summary
                finally:
                    progress.request.clear()
                    progress.deleteLater()
                if result["changed"]:
                    def change():
                        stream = TemporaryFile()
                        try:
                            with (folder / "result.pdf").open("rb") as source:
                                copyfileobj(source, stream)
                            stream.seek(0)
                            candidate = pdfium.PdfDocument(stream, password=self.password)
                            try:
                                candidate.init_forms()
                            except Exception:
                                candidate.close()
                                raise
                        except Exception:
                            stream.close()
                            raise
                        self.doc.close()
                        if self.history_source is not None:
                            self.history_source.close()
                        self.doc, self.history_source = candidate, stream
                    if not self.apply_edit(change, self.index):
                        return
                self.status.setText(f"OCR · Reconocidas: {result['changed']} · Con texto previo: "
                                    f"{result['skipped']} · Sin texto reconocido: {result['empty']}")
        except Exception as exc:
            QMessageBox.warning(self, "Reconocimiento local", str(exc))
        finally:
            if 'options' in locals():
                options.deleteLater()

    def crop_or_split(self):
        if self.page is None or not self.allowed(3):
            return
        from pdf_crop import CropDialog, crop_pages
        dialog = CropDialog(self.doc, self.selected_pages(), self.index, self)
        if dialog.exec() == QDialog.Accepted:
            pages, areas = dialog.targets, dialog.areas()
            self.apply_edit(lambda: crop_pages(self.doc, pages, areas), pages[0])
        dialog.deleteLater()

    def rotate(self):
        if self.page is None or not self.allowed(3):
            return
        pages = self.selected_pages()

        def change():
            for number in pages:
                with closing(self.doc[number]) as page:
                    page.set_rotation((page.get_rotation() + 90) % 360)
        if self.apply_edit(change, self.index):
            for number in pages:
                self.thumbs.item(number).setSelected(True)

    def drop_pages(self, boundary):
        pages = self.selected_pages()
        self.move_group(pages, boundary - sum(number < boundary for number in pages))

    def move_group(self, pages, dest):
        if not (self.permissions & 8 or self.allowed(10)):
            return
        if pages == list(range(dest, dest + len(pages))):
            return

        def change():
            indices = (ctypes.c_int * len(pages))(*pages)
            if not raw.FPDF_MovePages(self.doc, indices, len(pages), dest):
                raise ValueError("No se pudieron mover las páginas.")
        if self.apply_edit(change, dest):
            for i in range(dest, dest + len(pages)):
                self.thumbs.item(i).setSelected(True)

    def move(self):
        if self.page is None:
            return
        pages = self.selected_pages()
        n, ok = QInputDialog.getInt(self, "Mover páginas", "Posición final de la primera página",
                                    pages[0] + 1, 1, len(self.doc) - len(pages) + 1)
        if ok:
            self.move_group(pages, n - 1)

    def delete_page(self):
        if self.page is None or not (self.permissions & 8 or self.allowed(10)):
            return
        pages = self.selected_pages()
        if len(pages) == len(self.doc):
            QMessageBox.information(self, "Eliminar páginas", "El PDF debe conservar al menos una página.")
            return
        if QMessageBox.question(self, "Eliminar páginas", f"¿Quitar {len(pages)} página(s) de la copia?",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return

        def change():
            for number in reversed(pages):
                self.doc.del_page(number)
        self.apply_edit(change, min(pages[0], len(self.doc) - len(pages) - 1))

    def choose_pages(self, title, count, default):
        text, accepted = QInputDialog.getText(
            self, title, f"Páginas de 1 a {count} (p. ej., 1,3-5)", text=default
        )
        return page_range(text, count) if accepted else None

    def insert_pages(self):
        if self.page is None or not (self.permissions & 8 or self.allowed(10)):
            return
        title = "Insertar páginas de otro PDF"
        path, _ = QFileDialog.getOpenFileName(self, title, str(self.path.parent), "Documento PDF (*.pdf)")
        if not path:
            return
        try:
            candidate, _ = self.read_document(path)
            if candidate is None:
                return
            with closing(candidate) as source:
                if not raw.FPDF_GetDocPermissions(source) & 16:
                    raise ValueError("El PDF de origen restringe la copia de páginas.")
                if not len(source):
                    raise ValueError("El PDF de origen no tiene páginas.")
                default = f"1-{len(source)}" if len(source) > 1 else "1"
                pages = self.choose_pages(title, len(source), default)
                if pages is None:
                    return
                index, accepted = QInputDialog.getInt(
                    self, title, "Posición de la primera página insertada", self.index + 2, 1, len(self.doc) + 1
                )
                if not accepted:
                    return
                self.apply_edit(lambda: self.doc.import_pages(source, pages, index - 1), index - 1)
        except (OSError, ValueError, pdfium.PdfiumError) as exc:
            if self.page is None:
                self.rebuild_pages(self.index)
            QMessageBox.warning(self, title, str(exc))
            return

    def insert_blank(self):
        if self.page is None or not (self.permissions & 8 or self.allowed(10)):
            return
        width, height = self.page.get_size()
        index = self.index + 1
        def change():
            with closing(self.doc.new_page(width, height, index)):
                pass
        self.apply_edit(change, index)

    def export_pages(self):
        if self.doc is None or not self.allowed(4):
            return
        title = "Exportar páginas PDF"
        try:
            pages = self.choose_pages(title, len(self.doc), ",".join(str(i + 1) for i in self.selected_pages()))
            if pages is None:
                return
            target, _ = QFileDialog.getSaveFileName(
                self, title, str(self.path.with_stem(self.path.stem + " - páginas")), "Documento PDF (*.pdf)"
            )
            if not target:
                return
            with closing(pdfium.PdfDocument.new()) as output:
                output.import_pages(self.doc, pages)
                save_copy(output, self.path, target)
        except (OSError, ValueError, pdfium.PdfiumError) as exc:
            QMessageBox.warning(self, title, str(exc))
            return
        self.status.setText("Páginas exportadas · " + Path(target).name)

    def print_dialog(self):
        if self.doc is None or not self.allowed(2):
            return
        printer = QPrinter(QPrinter.HighResolution)
        dialog = QPrintDialog(printer, self)
        dialog.setMinMax(1, len(self.doc))
        dialog.setFromTo(1, len(self.doc))
        if dialog.exec() == QDialog.Accepted:
            try:
                self.print_pages(printer)
            except Exception as exc:
                QMessageBox.warning(self, "Imprimir PDF", str(exc))

    def print_pages(self, printer):
        start = printer.fromPage() or 1
        end = printer.toPage() or len(self.doc)
        painter = QPainter()
        if not painter.begin(printer):
            raise OSError("No se pudo iniciar la impresión.")
        try:
            for n in range(start - 1, min(end, len(self.doc))):
                if n != start - 1 and not printer.newPage():
                    raise OSError("No se pudo imprimir la página.")
                with closing(self.doc[n]) as page:
                    image, _ = render_page(page, min(300, printer.resolution()) / 72)
                area = painter.viewport()
                size = image.size().scaled(area.size(), Qt.KeepAspectRatio)
                dest = QRect(QPoint(), size)
                dest.moveCenter(area.center())
                painter.drawImage(dest, image)
        except Exception:
            printer.abort()
            raise
        finally:
            painter.end()

    def save(self):
        if self.doc is None:
            return False
        name, _ = QFileDialog.getSaveFileName(
            self,
            "Guardar copia PDF",
            str(self.path.with_stem(self.path.stem + " - editado")),
            "Documento PDF (*.pdf)",
        )
        if not name:
            return False
        try:
            save_copy(self.doc, self.path, name, self.password)
        except Exception as exc:
            QMessageBox.warning(self, "No se pudo guardar la copia", str(exc))
            return False
        self.dirty = False
        self.update_header()
        self.saved_revision = self.revision
        self.status.setText("Copia guardada · " + Path(name).name)
        return True

    def may_leave(self):
        if not self.dirty:
            return True
        answer = QMessageBox.question(
            self,
            "Cambios en PDF Editor",
            "¿Guardar una copia con los cambios?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            QMessageBox.Save,
        )
        return self.save() if answer == QMessageBox.Save else answer == QMessageBox.Discard

    def close_document(self):
        if self.may_leave():
            self.release()

    def release(self):
        for timer in (self.draw_timer, self.thumb_timer, self.search_timer):
            timer.stop()
        self.clear_page()
        if self.doc is not None:
            self.doc.close()
        if self.history_source is not None:
            self.history_source.close()
            self.history_source = None
        for stack in (self.undo_stack, self.redo_stack):
            for state in stack:
                state[0].close()
            stack.clear()
        self.revision = self.saved_revision = object()
        self.doc = self.path = self.password = None
        self.dirty = False
        self.hits = []
        self.selected_text = ""
        self.canvas.clear()
        self.thumbs.blockSignals(True)
        self.thumbs.clear()
        self.thumbs.blockSignals(False)
        self.outline.clear()
        self.update_header()
