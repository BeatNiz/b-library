"""HT page canvas and lettering workspace."""

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QLineF, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QKeySequence,
    QPainter,
    QPen,
    QPixmap,
    QShortcut,
    QUndoCommand,
    QUndoStack,
)
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMessageBox,
    QMenu,
    QPlainTextEdit,
    QProgressDialog,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from books import Book
from balloon_preview import BalloonPreview
from ht_script import ScriptPanel, draw_numbers
from ht_styles import StyleChange, StyleDialog
from lettering import STYLE_NAMES, project_styles
from lettering import composite, dialogue_fit, draw_layer, export_comic, page_image, read_project, write_project
from theme import ASSETS, bundled_family, cover_art, glyph

DEFAULT_FONTS = (
    "Comic Neue",
    "Bangers",
    "Kalam",
    "Comic Sans MS",
    "Segoe Print",
    "Impact",
    "Arial",
    "Verdana",
    "Georgia",
    "Times New Roman",
)


@lru_cache(maxsize=1)
def load_studio_fonts():
    for name in ("comicneue/ComicNeue-Regular.ttf", "bangers/Bangers-Regular.ttf", "kalam/Kalam-Regular.ttf"):
        bundled_family(ASSETS / "fonts" / name)


class StudioIllustration(QWidget):
    def __init__(self):
        super().__init__()
        self.art = QPixmap(str(cover_art()))
        self.setMinimumSize(160, 90)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        rect = QRectF(self.rect())
        if not self.art.isNull():
            width = min(self.art.width(), self.art.height() * rect.width() / rect.height())
            p.drawPixmap(
                rect, self.art, QRectF(self.art.width() - width, 0, width, self.art.height())
            )
        box = QRectF(14, 12, min(158, rect.width() - 30), min(64, rect.height() * 0.5))
        p.setPen(QPen(QColor("#22212c"), 2))
        p.setBrush(QColor("#fff7df"))
        p.drawEllipse(box)
        font = QFont("Comic Neue")
        font.setBold(True)
        font.setPixelSize(int(box.height() * 0.46))
        p.setFont(font)
        p.drawText(box, Qt.AlignCenter, "¡Hola!")
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor("#84f2d7"), 1, Qt.DashLine))
        p.drawRect(box)
        p.setBrush(QColor("#84f2d7"))
        for corner in (box.topLeft(), box.topRight(), box.bottomLeft(), box.bottomRight()):
            p.drawRect(QRectF(corner.x() - 2, corner.y() - 2, 4, 4))
        p.end()


class PageCanvas(QGraphicsView):
    region = Signal(object)
    stroke = Signal(list)
    sample = Signal(str)
    edit_at = Signal(object)

    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.picture = self.scene().addPixmap(QPixmap())
        self.picture.setTransformationMode(Qt.SmoothTransformation)
        self.setBackgroundBrush(QColor("#151821"))
        self.setRenderHint(QPainter.SmoothPixmapTransform)
        self.setMouseTracking(True)
        self.setAccessibleName("Lienzo de tradumaquetación")
        self.viewport().setCursor(Qt.CrossCursor)
        self.mode, self.color, self.diameter = "mask", "#ffffff", 18
        self.script_boxes = []
        self.script_active = None
        self.start = None
        self.points = []
        self.zoom = 1.0

    def display(self, image, fit=False):
        self.image = image
        self.picture.setPixmap(QPixmap.fromImage(image))
        self.scene().setSceneRect(self.picture.boundingRect())
        if fit:
            self.zoom = 1.0
            self.scale_page()

    def scale_page(self):
        if not self.sceneRect().isEmpty():
            self.fitInView(self.sceneRect(), Qt.KeepAspectRatio)
            self.scale(self.zoom, self.zoom)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "zoom"):
            self.scale_page()

    def point(self, event):
        p = self.mapToScene(event.position().toPoint())
        r = self.picture.boundingRect()
        return QPointF(max(0, min(r.width(), p.x())), max(0, min(r.height(), p.y())))

    def mousePressEvent(self, event):
        pos = self.mapToScene(event.position().toPoint())
        if event.button() != Qt.LeftButton or not self.picture.boundingRect().contains(pos):
            return super().mousePressEvent(event)
        if self.mode == "sample":
            x = min(self.image.width() - 1, int(pos.x()))
            y = min(self.image.height() - 1, int(pos.y()))
            self.sample.emit(self.image.pixelColor(x, y).name())
        else:
            self.start = self.end = self.point(event)
            self.points = [[self.start.x(), self.start.y()]]
            self.viewport().update()

    def mouseMoveEvent(self, event):
        if self.start is None:
            return super().mouseMoveEvent(event)
        point = self.point(event)
        if self.mode == "brush" and QLineF(point, self.end).length() >= 1:
            self.points.append([point.x(), point.y()])
        self.end = point
        self.viewport().update()

    def mouseReleaseEvent(self, event):
        if self.start is None or event.button() != Qt.LeftButton:
            return super().mouseReleaseEvent(event)
        end = self.point(event)
        start, self.start = self.start, None
        self.viewport().update()
        if self.mode == "brush":
            if [end.x(), end.y()] != self.points[-1]:
                self.points.append([end.x(), end.y()])
            self.stroke.emit(self.points)
        else:
            rect = QRectF(start, end).normalized()
            if rect.width() >= 2 and rect.height() >= 2:
                self.region.emit(rect)
            elif self.mode == "text":
                self.edit_at.emit(start)

    def drawForeground(self, painter, area):
        draw_numbers(painter, self.script_boxes, self.script_active)
        if self.start is None:
            return
        painter.save()
        if self.mode == "brush":
            painter.setRenderHint(QPainter.Antialiasing)
            draw_layer(
                painter,
                {
                    "kind": "brush",
                    "points": self.points,
                    "width": self.diameter,
                    "color": self.color,
                },
            )
        else:
            rect = QRectF(self.start, self.end).normalized()
            pen = QPen(QColor("#60e4c6"), 1, Qt.DashLine)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.setBrush(
                QColor(self.color) if self.mode == "mask" else QColor(90, 220, 190, 45)
            )
            painter.drawRect(rect)
        painter.restore()


class LayerChange(QUndoCommand):
    def __init__(self, editor, page, pos, old, new):
        super().__init__()
        self.editor, self.page, self.pos = editor, page, pos
        self.old, self.new = old, new

    def replace(self, old, new):
        layers = self.editor.layers.setdefault(self.page, [])
        if old is not None:
            del layers[self.pos]
        if new is not None:
            layers.insert(self.pos, new)
        if not layers:
            del self.editor.layers[self.page]
        self.editor.show_page(self.page)

    def redo(self):
        self.replace(self.old, self.new)

    def undo(self):
        self.replace(self.new, self.old)


class LetterDialog(QDialog):
    def __init__(self, editor, existing, rect, position=None):
        super().__init__(editor)
        self.setWindowTitle("Editar traducción" if existing else "Escribir traducción")
        self.resize(760, 445)
        self.remove = False
        self.editor = editor
        layout = QVBoxLayout(self)
        body = QHBoxLayout()
        layout.addLayout(body, 1)
        controls = QVBoxLayout()
        body.addLayout(controls, 1)
        form = QFormLayout()
        controls.addLayout(form)
        self.style_choice = QComboBox()
        self.style_choice.setToolTip("Los globos vinculados se actualizan desde Estilos del proyecto.")
        self.style_choice.addItem("Individual", None)
        for key, name in STYLE_NAMES.items():
            self.style_choice.addItem(name, key)
        form.addRow("Estilo del proyecto", self.style_choice)
        self.extra_format = {k: existing[k] for k in ("spacing","align","outline","outline_color")
                             if existing and k in existing}
        row = QHBoxLayout()
        self.family = QComboBox()
        self.family.addItems(editor.fonts)
        family = existing["font"] if existing else editor.last_font
        if self.family.findText(family) < 0:
            self.family.addItem(family)
        self.family.setCurrentText(family)
        row.addWidget(self.family, 1)
        self.add_font_button = add = QPushButton("Añadir fuente…")
        add.clicked.connect(self.add_font)
        row.addWidget(add)
        form.addRow("Fuente", row)
        self.size = QSpinBox()
        self.size.setRange(1, 512)
        self.size.setSuffix(" px")
        self.size.setValue(existing["size"] if existing else editor.last_size)
        form.addRow("Tamaño de letra", self.size)
        self.auto_fit = QCheckBox("Reducir tamaño para encajar")
        self.auto_fit.setChecked(existing.get("auto_fit", True) if existing else True)
        form.addRow(self.auto_fit)
        self.ink = QPushButton()
        self.set_ink(existing["color"] if existing else editor.last_ink)
        self.ink.clicked.connect(self.pick_ink)
        form.addRow("Tinta", self.ink)
        self.text = QPlainTextEdit()
        self.text.setPlaceholderText("Escribe la traducción del globo…")
        self.text.setPlainText(existing["text"] if existing else "")
        self.text.setAccessibleName("Traducción")
        controls.addWidget(self.text, 1)
        layers = editor.layers.get(editor.index, [])
        background = editor.canvas.image if position is None else composite(editor.base, layers[:position])
        above = [] if position is None else layers[position+1:]
        right = QVBoxLayout()
        body.addLayout(right, 1)
        right.addWidget(QLabel("Vista previa del globo"))
        self.preview = BalloonPreview(background, above, rect)
        right.addWidget(self.preview, 1)
        hint = QLabel("Arrastra un borde o una esquina para ajustar la caja.")
        hint.setWordWrap(True)
        right.addWidget(hint)
        feedback = QHBoxLayout()
        layout.addLayout(feedback)
        self.warning_icon = QLabel()
        self.warning_icon.setPixmap(self.style().standardIcon(QStyle.SP_MessageBoxWarning).pixmap(18, 18))
        feedback.addWidget(self.warning_icon)
        self.fit_status = QLabel()
        self.fit_status.setWordWrap(True)
        feedback.addWidget(self.fit_status, 1)
        self.preview.resized.connect(self.refresh_preview)
        self.text.textChanged.connect(self.refresh_preview)
        self.size.valueChanged.connect(self.refresh_preview)
        self.family.currentTextChanged.connect(self.refresh_preview)
        self.auto_fit.toggled.connect(self.refresh_preview)
        self.refresh_preview()
        self.family.currentTextChanged.connect(self.preview_font)
        self.preview_font(self.family.currentText())
        buttons = QDialogButtonBox()
        save = buttons.addButton("Aplicar", QDialogButtonBox.AcceptRole)
        save.setEnabled(bool(self.text.toPlainText().strip()))
        self.text.textChanged.connect(
            lambda: save.setEnabled(bool(self.text.toPlainText().strip()))
        )
        buttons.addButton("Cancelar", QDialogButtonBox.RejectRole)
        if existing:
            delete = buttons.addButton("Quitar texto", QDialogButtonBox.ActionRole)
            delete.clicked.connect(self.delete_text)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.style_choice.currentIndexChanged.connect(self.select_style)
        if existing and existing.get("style"):
            self.style_choice.setCurrentIndex(self.style_choice.findData(existing["style"]))
        self.text.setFocus()

    def select_style(self):
        key = self.style_choice.currentData()
        if key:
            style = self.editor.styles[key]
            if self.family.findText(style["font"]) < 0:
                self.family.addItem(style["font"])
            self.family.setCurrentText(style["font"])
            self.size.setValue(style["size"])
            self.set_ink(style["color"])
            self.extra_format = {k: style[k] for k in ("spacing","align","outline","outline_color")}
        for control in (self.family,self.size,self.ink,self.add_font_button):
            control.setEnabled(not key)
        self.refresh_preview()

    def draft(self):
        area = self.preview.area
        layer = {"kind": "text", "rect": [area.x(), area.y(), area.width(), area.height()],
                 "font": self.family.currentText(), "size": self.size.value(), "color": self.color,
                 "text": self.text.toPlainText().strip()}
        layer.update(self.extra_format)
        key = self.style_choice.currentData()
        if key:
            layer.update(self.editor.styles[key], style=key)
        if not self.auto_fit.isChecked():
            layer["auto_fit"] = False
        return layer

    def refresh_preview(self):
        layer = self.draft()
        size, clipped = dialogue_fit(layer)
        self.preview.layer = layer
        self.preview.fit = size, clipped
        if not layer["text"]:
            status = ""
        elif clipped:
            status = "Desborde: parte de la traducción quedará fuera. Amplía la caja o reduce la letra."
        elif size < layer["size"]:
            status = f"El texto rebasa la caja a {layer['size']} px. Se ajustó a {size} px y cabe completo."
        else:
            status = f"La traducción cabe a {size} px."
        self.warning_icon.setVisible(bool(layer["text"]) and clipped)
        self.fit_status.setText(status)
        self.preview.update()

    def preview_font(self, family):
        self.text.document().setDefaultFont(QFont(family, 14))

    def delete_text(self):
        self.remove = True
        self.accept()

    def add_font(self):
        font, ok = QInputDialog.getItem(
            self,
            "Añadir fuente del sistema",
            "Familia instalada",
            self.editor.system_fonts,
            editable=False,
        )
        if ok and font:
            self.editor.remember_font(font)
            if self.family.findText(font) < 0:
                self.family.addItem(font)
            self.family.setCurrentText(font)

    def set_ink(self, color):
        self.color = color
        self.ink.setText(color.upper())
        self.ink.setStyleSheet(f"border-left: 12px solid {color};")

    def pick_ink(self):
        color = QColorDialog.getColor(QColor(self.color), self, "Color de la traducción")
        if color.isValid():
            self.set_ink(color.name())
            self.refresh_preview()


def action(text, fn, icon=None):
    b = QPushButton(text)
    if icon:
        b.setIcon(glyph(icon))
    b.clicked.connect(lambda: fn())
    return b


class LetteringEditor(QWidget):
    def __init__(self, settings, parent=None, *, manga_for=None):
        super().__init__(parent)
        self.settings = settings
        self.manga_for = manga_for
        self.script_direction = "ltr"
        self.book = self.base = self.project = None
        self.index = 0
        self.layers = {}
        self.styles = project_styles()
        self.history = QUndoStack(self)
        load_studio_fonts()
        self.system_fonts = sorted(QFontDatabase.families(), key=str.casefold)
        preferred = [f for f in DEFAULT_FONTS if f in self.system_fonts]
        candidates = (
            preferred + ["Segoe UI", "Tahoma", "Calibri", "Courier New"] + self.system_fonts
        )
        self.fonts = list(dict.fromkeys(f for f in candidates if f in self.system_fonts))[
            :10
        ] or list(DEFAULT_FONTS)
        for f in settings.value("ht/fonts", [], type=list):
            if f in self.system_fonts and f not in self.fonts:
                self.fonts.append(f)
        self.last_font, self.last_size, self.last_ink = self.fonts[0], 36, "#16151b"
        self.setObjectName("letteringStudio")
        layout = QVBoxLayout(self)
        header = QFrame()
        header.setObjectName("studioHeader")
        top = QVBoxLayout(header)
        title = QLabel("Herramientas para Tradumaquetas")
        title.setObjectName("studioTitle")
        top.addWidget(title)
        bar = QHBoxLayout()
        top.addLayout(bar)
        self.document_name = QLabel("Sin documento")
        self.document_name.setTextFormat(Qt.PlainText)
        self.document_name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        bar.addWidget(self.document_name, 1)
        self.open_button = action("Abrir…", self.pick, "open")
        bar.addWidget(self.open_button)
        self.save_button = action("Guardar proyecto…", self.save, "edit")
        self.export_button = action("Exportar cómic…", self.export, "transfer")
        bar.addWidget(self.save_button)
        bar.addWidget(self.export_button)
        self.close_button = action("Cerrar", self.close_document)
        bar.addWidget(self.close_button)
        layout.addWidget(header)
        body = QHBoxLayout()
        layout.addLayout(body, 1)
        self.tools = QScrollArea()
        self.tools.setWidgetResizable(True)
        self.tools.setFixedWidth(178)
        self.tools.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        panel = QWidget()
        self.tools.setWidget(panel)
        rail = QVBoxLayout(panel)
        rail.addWidget(QLabel("Herramientas"))
        self.modes = QButtonGroup(self)
        self.tool_buttons = {}
        self.canvas = PageCanvas()
        for key, name in (
            ("mask", "Cubrir área"),
            ("brush", "Pincel"),
            ("sample", "Tomar color"),
            ("text", "Rotular"),
        ):
            b = QPushButton(name)
            b.setCheckable(True)
            self.modes.addButton(b)
            rail.addWidget(b)
            self.tool_buttons[key] = b
            b.clicked.connect(lambda checked=False, mode=key: self.choose_tool(mode))
        self.tool_buttons["mask"].setChecked(True)
        self.paint_color = action("Fondo", self.pick_color)
        rail.addWidget(self.paint_color)
        styles_button = QPushButton("Estilos del proyecto")
        styles_menu = QMenu(styles_button)
        for key, label in STYLE_NAMES.items():
            styles_menu.addAction(label + "…", lambda checked=False, k=key: self.edit_style(k))
        styles_button.setMenu(styles_menu)
        rail.addWidget(styles_button)
        self.set_color("#ffffff")
        rail.addWidget(QLabel("Grosor del pincel"))
        self.width = QSpinBox()
        self.width.setRange(1, 512)
        self.width.setSuffix(" px")
        self.width.setValue(18)
        self.width.valueChanged.connect(lambda v: setattr(self.canvas, "diameter", v))
        rail.addWidget(self.width)
        rail.addStretch()
        self.undo_button = action("Deshacer", self.history.undo)
        self.redo_button = action("Rehacer", self.history.redo)
        rail.addWidget(self.undo_button)
        rail.addWidget(self.redo_button)
        self.history.canUndoChanged.connect(self.undo_button.setEnabled)
        self.history.canRedoChanged.connect(self.redo_button.setEnabled)
        self.undo_button.setEnabled(False)
        self.redo_button.setEnabled(False)
        body.addWidget(self.tools)
        self.empty = QFrame()
        self.empty.setObjectName("studioCover")
        welcome = QHBoxLayout(self.empty)
        welcome.setContentsMargins(14, 14, 14, 14)
        welcome.addWidget(StudioIllustration(), 1)
        intro = QVBoxLayout()
        intro.setContentsMargins(16, 0, 12, 0)
        intro.addStretch()
        start = QLabel("Traducir un cómic")
        start.setObjectName("studioTitle")
        intro.addWidget(start)
        info = QLabel(
            "Limpia los globos y rotula tu traducción. Abre un PDF, CBR, CBZ o retoma un proyecto HT."
        )
        info.setWordWrap(True)
        intro.addWidget(info)
        self.start_button = action("Abrir documento…", self.pick)
        self.start_button.setObjectName("studioStart")
        intro.addWidget(self.start_button, 0, Qt.AlignLeft)
        intro.addStretch()
        welcome.addLayout(intro, 1)
        body.addWidget(self.empty, 1)
        body.addWidget(self.canvas, 1)
        self.script = ScriptPanel(self)
        body.addWidget(self.script)
        self.script.hide()
        self.canvas.region.connect(self.region)
        self.canvas.stroke.connect(
            lambda points: self.change(
                {
                    "kind": "brush",
                    "points": points,
                    "color": self.canvas.color,
                    "width": self.width.value(),
                }
            )
        )
        self.canvas.sample.connect(self.sample_color)
        self.canvas.edit_at.connect(self.edit_at)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)
        self.footer = QWidget()
        foot = QHBoxLayout(self.footer)
        foot.setContentsMargins(0, 0, 0, 0)
        foot.addWidget(QLabel("Página"))
        self.page = QSpinBox()
        self.page.setKeyboardTracking(False)
        self.page.valueChanged.connect(lambda v: self.show_page(v - 1))
        foot.addWidget(self.page)
        self.script_button = QPushButton("Guion")
        self.script_button.setToolTip("Mostrar el guion de traducción de la página")
        self.script_button.setCheckable(True)
        self.script_button.toggled.connect(self.refresh_script)
        foot.addWidget(self.script_button)
        foot.addStretch()
        foot.addWidget(action("−", lambda: self.zoom(1 / 1.4)))
        foot.addWidget(action("Ajustar", lambda: self.zoom(0)))
        foot.addWidget(action("+", lambda: self.zoom(1.4)))
        layout.addWidget(self.footer)
        self.history.cleanChanged.connect(self.update_title)
        for key, fn in (
            ("Ctrl+Z", self.history.undo),
            ("Ctrl+Y", self.history.redo),
            ("Ctrl+S", self.save),
        ):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.setContext(Qt.WidgetWithChildrenShortcut)
            shortcut.activated.connect(fn)
        self.previous_paint = "mask"
        self.choose_tool("mask")
        self.update_widgets()

    def update_widgets(self):
        loaded = self.book is not None
        self.empty.setVisible(not loaded)
        for w in (self.tools, self.canvas, self.footer, self.hint):
            w.setVisible(loaded)
        for w in (
            self.document_name,
            self.open_button,
            self.save_button,
            self.export_button,
            self.close_button,
        ):
            w.setVisible(loaded)
        self.update_title()

    def update_title(self, *_):
        if self.book:
            name = (self.project or self.book.path).name
            self.document_name.setText(name + ("  •" if not self.history.isClean() else ""))
            self.document_name.setToolTip(str(self.project or self.book.path))

    def remember_font(self, font):
        if font not in self.fonts:
            self.fonts.append(font)
            extra = self.settings.value("ht/fonts", [], type=list)
            self.settings.setValue("ht/fonts", list(dict.fromkeys([*extra, font])))

    def zoom(self, factor):
        self.canvas.zoom = max(1, min(12, self.canvas.zoom * factor)) if factor else 1
        self.canvas.scale_page()

    def choose_tool(self, mode):
        if mode == "sample" and self.canvas.mode in ("brush", "mask"):
            self.previous_paint = self.canvas.mode
        self.canvas.mode = mode
        self.tool_buttons[mode].setChecked(True)
        self.hint.setText(
            {
                "mask": "Arrastra un rectángulo sobre el texto original.",
                "brush": "Pinta sobre las letras con el color de fondo.",
                "sample": "Haz clic en el fondo del globo para tomar su color.",
                "text": "Arrastra un recuadro para escribir. Haz clic sobre una traducción para editarla.",
            }[mode]
        )

    def set_color(self, color):
        self.canvas.color = color
        self.paint_color.setStyleSheet(f"border-left: 12px solid {color};")
        self.paint_color.setText("Fondo " + color.upper())

    def pick_color(self):
        color = QColorDialog.getColor(QColor(self.canvas.color), self, "Color de limpieza")
        if color.isValid():
            self.set_color(color.name())

    def sample_color(self, color):
        self.set_color(color)
        self.choose_tool(self.previous_paint)

    def region(self, rect):
        coords = [rect.x(), rect.y(), rect.width(), rect.height()]
        if self.canvas.mode == "text":
            self.letter(coords)
        else:
            self.change({"kind": "mask", "rect": coords, "color": self.canvas.color})

    def edit_at(self, point):
        layers = self.layers.get(self.index, [])
        for i in reversed(range(len(layers))):
            layer = layers[i]
            if layer["kind"] == "text" and QRectF(*layer["rect"]).contains(point):
                self.letter(layer["rect"], i)
                break

    def edit_style(self, key):
        if self.book is None:
            return
        dialog = StyleDialog(self, key)
        if dialog.exec() == QDialog.Accepted:
            style = dialog.definition()
            if style != self.styles[key]:
                self.history.push(StyleChange(self, key, style))
        dialog.deleteLater()

    def letter(self, rect, position=None):
        old = self.layers[self.index][position] if position is not None else None
        dialog = LetterDialog(self, old, rect, position)
        if dialog.exec() == QDialog.Accepted:
            if dialog.remove:
                self.change(None, position)
            else:
                self.last_font = dialog.family.currentText()
                self.last_size = dialog.size.value()
                self.last_ink = dialog.color
                draft = dialog.draft()
                if old is not None:
                    if "script_rank" in old:
                        draft["script_rank"] = old["script_rank"]
                    if old.get("reviewed") and draft["text"] == old["text"]:
                        draft["reviewed"] = True
                self.change(draft, position)
        dialog.deleteLater()

    def change(self, new, position=None):
        layers = self.layers.get(self.index, [])
        old = layers[position] if position is not None else None
        if new != old:
            self.history.push(
                LayerChange(
                    self, self.index, len(layers) if position is None else position, old, new
                )
            )

    def show_page(self, index):
        if not self.book or not 0 <= index < self.book.count:
            return
        changed = index != self.index
        if changed:
            try:
                base = page_image(self.book, index)
            except Exception as exc:
                QMessageBox.warning(self, "No se pudo cargar la página", str(exc))
                self.set_page_control()
                return
            self.base, self.index = base, index
        self.set_page_control()
        self.canvas.display(composite(self.base, self.layers.get(index, [])), changed)
        self.refresh_script()

    def refresh_script(self):
        opened = self.book is not None and self.script_button.isChecked()
        self.script.setVisible(opened)
        if opened:
            self.script.refresh()
        else:
            self.canvas.script_boxes = []
            self.canvas.script_active = None
            self.canvas.viewport().update()

    def set_page_control(self):
        self.page.blockSignals(True)
        self.page.setRange(1, self.book.count)
        self.page.setSuffix(f" / {self.book.count}")
        self.page.setValue(self.index + 1)
        self.page.blockSignals(False)

    def pick(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Abrir en HT", "", "Cómics y proyectos (*.cbz *.cbr *.cbt *.cb7 *.pdf *.bht)"
        )
        if path:
            self.open_document(path)

    def open_document(self, path):
        if not self.may_leave():
            return False
        target = Path(path)
        project = target if target.suffix.lower() == ".bht" else None
        book = None
        try:
            layers, index, styles, direction = {}, 0, project_styles(), None
            if project:
                source, count, index, layers, styles, direction = read_project(project, with_script=True)
                if not source.is_file():
                    found, _ = QFileDialog.getOpenFileName(
                        self, f"Localizar {source.name}", "", f"Archivo original (*{source.suffix})"
                    )
                    if not found:
                        return False
                    source = Path(found)
            else:
                source = target
            book = Book(source)
            if project and book.count != count:
                raise ValueError("El número de páginas no coincide con el proyecto.")
            base = page_image(book, index)
            if direction is None:
                direction = "rtl" if self.manga_for and self.manga_for(book.path) else "ltr"
        except Exception as exc:
            if book:
                book.close()
            QMessageBox.warning(self, "No se pudo abrir en HT", str(exc))
            return False
        if self.book:
            self.book.close()
        self.history.clear()
        self.styles = styles
        self.script_direction = direction
        self.script.page = None
        self.book, self.index, self.project, self.base, self.layers = (
            book,
            index,
            project,
            base,
            layers,
        )
        self.update_widgets()
        self.set_page_control()
        self.canvas.display(composite(base, layers.get(index, [])), True)
        self.refresh_script()
        return True

    def save(self):
        if not self.book:
            return False
        path = self.project
        if not path:
            name, _ = QFileDialog.getSaveFileName(
                self,
                "Guardar proyecto editable",
                str(self.book.path.with_suffix(".bht")),
                "Proyecto HT (*.bht)",
            )
            if not name:
                return False
            path = Path(name)
        try:
            write_project(path, self.book, self.index, self.layers, self.styles, direction=self.script_direction)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "No se pudo guardar", str(exc))
            return False
        self.project = path
        self.history.setClean()
        self.update_title()
        return True

    def may_leave(self):
        if self.history.isClean():
            return True
        answer = QMessageBox.question(
            self,
            "Proyecto HT",
            "¿Guardar los cambios del proyecto antes de cerrar el documento?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            QMessageBox.Save,
        )
        if answer == QMessageBox.Save:
            return self.save()
        return answer == QMessageBox.Discard

    def export(self):
        if not self.book:
            return
        path, selected_format = QFileDialog.getSaveFileName(
            self,
            "Exportar traducción",
            str(self.book.path.with_name(self.book.path.stem + " - traducción")),
            "Cómic CBZ (*.cbz);;Cómic CBR (*.cbr)",
        )
        if not path:
            return
        target = Path(path)
        if not target.suffix:
            target = target.with_suffix(".cbr" if "*.cbr" in selected_format else ".cbz")
        progress = QProgressDialog("Preparando páginas…", "Cancelar", 0, self.book.count, self)
        progress.setWindowModality(Qt.WindowModal)
        progress.setAutoClose(False)
        progress.setAutoReset(False)

        def update(i):
            progress.setValue(i)
            return not progress.wasCanceled()

        try:
            if export_comic(target, self.book, self.layers, update):
                self.hint.setText(f"{target.suffix[1:].upper()} exportado · {target.name}")
        except Exception as exc:
            QMessageBox.warning(self, "No se pudo exportar", str(exc))
        finally:
            progress.close()
            progress.deleteLater()

    def close_document(self):
        if self.may_leave():
            self.release()
            self.history.clear()
            self.layers = {}
            self.base = self.project = None
            self.canvas.scene().setSceneRect(QRectF())
            self.canvas.picture.setPixmap(QPixmap())
            self.canvas.image = None
            self.refresh_script()
            self.update_widgets()

    def release(self):
        if self.book:
            self.book.close()
            self.book = None
