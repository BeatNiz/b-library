"""Contextual walkthrough anchored to the controls in B-Library."""

from shiboken6 import isValid

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

from theme import theme_color

SEEN_KEY = "tutorial/presentado"


def tour_steps(reader):
    if reader.book:
        return [
            (None, reader.tb, "Explora las páginas", "Miniaturas abre una tira de páginas. Elige una para saltar directamente a ella."),
            (None, reader.double, "Lee a doble página", "Activa Doble página para ver dos páginas juntas. La portada se muestra sola."),
            (None, reader.manga, "Cambia el sentido de lectura", "Manga ordena las páginas de derecha a izquierda. B-Library recuerda tu elección para este título."),
            (None, reader.mb, "Guarda una escena", "Abre Marcadores para guardar una página, darle nombre y añadir etiquetas. Después podrás encontrarla en Escenas y vistos."),
            (None, reader.home_button, "Vuelve a tu biblioteca", "Biblioteca te devuelve a la colección. Tu posición queda guardada para la próxima lectura."),
        ]
    collection = reader.collection
    def pdf_step():
        editor = reader.pe
        return editor, editor.open_button if editor.doc is not None else editor.start_button

    return [
        (collection, reader.collection_header.import_button, "Añade tu primer título", "Usa Importar archivos para añadir libros electrónicos, PDF y cómics. Con Importar carpeta puedes incorporar una serie completa con sus subcarpetas."),
        (collection, collection.new_shelf, "Organiza tu colección", "Crea carpetas para ordenar tu colección por serie, autor o género. Puedes reunir en ellas títulos guardados en distintos lugares del disco."),
        (collection, collection.stack, "Abre y marca tus lecturas", "Haz doble clic en una portada para leer. La estrella la guarda en Favoritos y el icono de libro la marca como leída. Dentro del lector encontrarás doble página, modo manga y marcadores."),
        (collection, collection.multi_select, "Selecciona varios títulos", "En Mi colección o Favoritos, pulsa Seleccionar y haz clic en cada título. Otro clic lo quita de la selección. Pulsa Listo cuando termines."),
        (collection, collection.select_all, "Selecciona los resultados del filtro", "Puedes filtrar primero por título, formato o estado. Seleccionar todo incluye todos los resultados, también los que están fuera de la pantalla. Quitar selección desmarca el grupo."),
        (collection, collection.batch_mark, "Marca el grupo", "Con uno o más títulos seleccionados, abre Marcar como… para añadir o quitar favoritos, o cambiar su estado de lectura. Sin empezar devuelve cada título a la primera página."),
        (collection, collection.batch_manage, "Agrupa o mueve los archivos", "En Gestionar selección, Agrupar en… reúne los accesos en una carpeta de la biblioteca. Mover en el dispositivo… traslada los archivos a una carpeta de Windows. Revisa las rutas antes de confirmar."),
        (collection, collection.batch_manage, "Retira accesos o envía archivos a la Papelera", "Dejar de gestionar… quita los accesos de la colección y conserva los originales. Borrar del dispositivo… envía los archivos seleccionados a la Papelera de reciclaje. Ambas opciones piden confirmación."),
        (reader.favorites, reader.favorites.title_query, "Encuentra tus favoritos", "Los títulos que marques con la estrella aparecen en Favoritos. Busca por nombre o usa los filtros de formato y estado."),
        (reader.library, reader.search.query, "Vuelve a una escena", "Busca un marcador por nombre o filtra por etiqueta. Un clic abre esa página. Más abajo, Vistos te permite retomar una lectura reciente."),
        (lambda: (reader.ht, reader.ht_tab), None, "Traduce una página", "En HT puedes limpiar el texto de los globos y escribir la traducción con la fuente que elijas."),
        (pdf_step, None, "Trabaja con un PDF", "Abre un documento en PE para buscar texto, consultar el índice y añadir anotaciones. Guarda una copia con los cambios."),
        (lambda: (reader.converter, reader.converter.inputs), None, "Crea un cómic con imágenes", "Añade imágenes o una carpeta, revisa el orden de las páginas y elige CBZ, CBR o PDF como formato de salida."),
        (collection, reader.settings_button, "Repite el tutorial cuando quieras", "Desde Ajustes puedes volver a iniciar el recorrido. Si lo abres mientras lees un libro, verás una guía de los controles de lectura."),
    ]


class GuidedTour(QWidget):
    finished = Signal()

    def __init__(self, reader):
        super().__init__(reader.centralWidget())
        self.reader = reader
        self.original_tab = reader.tabs.currentWidget()
        self.original_focus = reader.focusWidget()
        self.steps = tour_steps(reader)
        self.index = 0
        self.anchor = None
        self.highlight = QRect()
        self.setAccessibleName("Tutorial guiado")
        self.card = QFrame(self)
        self.card.setObjectName("tourCard")
        layout = QVBoxLayout(self.card)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(8)
        top = QHBoxLayout()
        self.counter = QLabel()
        self.counter.setObjectName("tourCounter")
        top.addWidget(self.counter)
        top.addStretch()
        self.skip = QPushButton("Omitir")
        self.skip.setAccessibleName("Omitir tutorial")
        self.skip.clicked.connect(self.finish)
        top.addWidget(self.skip)
        layout.addLayout(top)
        self.title = QLabel()
        self.title.setObjectName("section")
        self.title.setWordWrap(True)
        layout.addWidget(self.title)
        self.description = QLabel()
        self.description.setWordWrap(True)
        layout.addWidget(self.description)
        actions = QHBoxLayout()
        actions.addStretch()
        self.back = QPushButton("Anterior")
        self.back.clicked.connect(lambda: self.show_step(self.index - 1))
        actions.addWidget(self.back)
        self.forward = QPushButton()
        self.forward.setObjectName("primary")
        self.forward.clicked.connect(self.advance)
        actions.addWidget(self.forward)
        layout.addLayout(actions)

    def start(self):
        self.setGeometry(self.parentWidget().rect())
        QApplication.instance().installEventFilter(self)
        self.show()
        self.raise_()
        self.show_step(0)

    def show_step(self, index):
        self.index = index
        tab, self.anchor, title, body = self.steps[index]
        if callable(tab):
            tab, self.anchor = tab()
        if tab is not None:
            self.reader.tabs.setCurrentWidget(tab)
        collection = self.reader.collection
        collection.preview_selection_tools(
            self.anchor in (collection.select_all, collection.batch_mark, collection.batch_manage)
        )
        self.counter.setText(f"Tutorial  ·  {index + 1} de {len(self.steps)}")
        self.title.setText(title)
        self.description.setText(body)
        self.back.setEnabled(index > 0)
        self.forward.setText("Finalizar" if index + 1 == len(self.steps) else "Siguiente")
        self.forward.setAccessibleDescription(f"{self.counter.text()}. {title}. {body}")
        self.arrange()
        self.forward.setFocus(Qt.OtherFocusReason)

    def advance(self):
        if self.index + 1 == len(self.steps):
            self.finish()
        else:
            self.show_step(self.index + 1)

    def finish(self):
        QApplication.instance().removeEventFilter(self)
        self.reader.collection.preview_selection_tools(False)
        self.reader.tabs.setCurrentWidget(self.original_tab)
        self.hide()
        if self.original_focus is not None and isValid(self.original_focus) and self.original_focus.isVisible():
            self.original_focus.setFocus()
        self.finished.emit()
        self.deleteLater()

    def arrange(self):
        if self.anchor is None:
            return
        target = QRect(self.anchor.mapTo(self.parentWidget(), QPoint()), self.anchor.size())
        self.highlight = target.adjusted(-4, -4, 4, 4).intersected(self.rect())
        bounds = self.rect().adjusted(10, 10, -10, -10)
        width = min(390, bounds.width())
        height = self.card.layout().heightForWidth(width)
        self.card.resize(width, height)
        h = self.highlight
        candidates = [
            QPoint(h.center().x() - width // 2, h.bottom() + 12),
            QPoint(h.center().x() - width // 2, h.top() - height - 12),
            QPoint(h.right() + 12, h.center().y() - height // 2),
            QPoint(h.left() - width - 12, h.center().y() - height // 2),
        ]
        def fit(pos):
            x = max(bounds.left(), min(pos.x(), bounds.right() - width + 1))
            y = max(bounds.top(), min(pos.y(), bounds.bottom() - height + 1))
            return QRect(QPoint(x, y), self.card.size())

        def overlap(rect):
            shared = rect.intersected(h)
            return shared.width() * shared.height() if not shared.isEmpty() else 0

        self.card.move(min(map(fit, candidates), key=overlap).topLeft())
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        shade = QPainterPath()
        shade.addRect(QRectF(self.rect()))
        hole = QPainterPath()
        hole.addRoundedRect(QRectF(self.highlight), 7, 7)
        painter.fillPath(shade.subtracted(hole), QColor(5, 9, 16, 179))
        painter.setPen(QPen(QColor(theme_color("#ffbe81")), 2))
        painter.drawPath(hole)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.highlight.contains(event.position().toPoint()):
            self.advance()

    def eventFilter(self, obj, event):
        kind = event.type()
        if obj is self.parentWidget() and kind == QEvent.Resize:
            self.setGeometry(self.parentWidget().rect())
            self.arrange()
        elif obj is self.anchor and kind in (QEvent.Resize, QEvent.Move, QEvent.Show):
            self.arrange()
        elif kind in (QEvent.Shortcut, QEvent.ShortcutOverride, QEvent.KeyPress):
            owner = obj if isinstance(obj, QWidget) else obj.parent()
            if not isinstance(owner, QWidget) or owner.window() is not self.reader:
                return False
            if kind == QEvent.Shortcut:
                return True
            if kind == QEvent.ShortcutOverride:
                event.accept()
                return True
            key = event.key()
            if key == Qt.Key_Escape:
                self.finish()
            elif key == Qt.Key_Right:
                self.advance()
            elif key == Qt.Key_Left and self.index:
                self.show_step(self.index - 1)
            elif key in (Qt.Key_Tab, Qt.Key_Backtab):
                buttons = [b for b in (self.skip, self.back, self.forward) if b.isEnabled()]
                current = QApplication.focusWidget()
                i = buttons.index(current) if current in buttons else -1
                delta = -1 if key == Qt.Key_Backtab or event.modifiers() & Qt.ShiftModifier else 1
                buttons[(i + delta) % len(buttons)].setFocus()
            elif key in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
                current = QApplication.focusWidget()
                if current in (self.skip, self.back, self.forward):
                    current.click()
            elif key == Qt.Key_F4 and event.modifiers() == Qt.AltModifier:
                return False
            return True
        return False
