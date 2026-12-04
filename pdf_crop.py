"""Visual crop and spread splitting in displayed-page coordinates."""
from contextlib import closing

import pypdfium2 as pdfium
from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QSpinBox, QVBoxLayout,
)

from pdf_document import page_range, render_page


def regions(margins, cut, split, right_first):
    left, top, right, bottom = (v / 100 for v in margins)
    right, bottom = 1 - right, 1 - bottom
    if left >= right - 1e-9 or top >= bottom - 1e-9:
        raise ValueError("Los márgenes deben dejar una parte de la página visible.")
    if not split:
        return [(left, top, right, bottom)]
    center = left + (right - left) * cut / 100
    halves = [(left, top, center, bottom), (center, top, right, bottom)]
    return halves[::-1] if right_first else halves


def pdf_box(page, region):
    x0, y0, x1, y1 = page.get_bbox()
    rotation = page.get_rotation()
    def point(u, v):
        x, y = {0: (u, 1-v), 90: (v, u), 180: (1-u, v), 270: (1-v, 1-u)}[rotation]
        return x0 + x * (x1-x0), y0 + y * (y1-y0)
    a, b = point(*region[:2]), point(*region[2:])
    return min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])


def crop_pages(doc, indices, areas):
    for index in sorted(indices, reverse=True):
        with closing(doc[index]) as page:
            boxes = [pdf_box(page, area) for area in areas]
        if len(boxes) == 2:
            with closing(pdfium.PdfDocument.new()) as duplicate:
                duplicate.import_pages(doc, [index])
                doc.import_pages(duplicate, [0], index + 1)
        for offset, box in enumerate(boxes):
            with closing(doc[index + offset]) as page:
                page.set_cropbox(*box)


class CropDialog(QDialog):
    def __init__(self, doc, selected, current, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.selected = selected
        self.current = current
        self.targets = []
        self.cached_index = None
        self.setWindowTitle("Recortar o dividir páginas")
        layout = QVBoxLayout(self)
        body = QHBoxLayout()
        layout.addLayout(body)
        form = QFormLayout()
        body.addLayout(form)
        self.mode = QComboBox()
        self.mode.addItems(["Recortar márgenes", "Dividir página doble"])
        form.addRow("Operación", self.mode)
        self.scope = QComboBox()
        self.scope.addItems(["Selección actual", "Todas", "Impares", "Pares", "Rango…"])
        form.addRow("Páginas", self.scope)
        self.ranges = QLineEdit()
        self.ranges.setPlaceholderText("1,3-5")
        form.addRow(self.ranges)
        self.margins = []
        for name in ("Izquierdo", "Superior", "Derecho", "Inferior"):
            field = QSpinBox()
            field.setRange(0, 99)
            field.setSuffix(" %")
            self.margins.append(field)
            form.addRow("Margen " + name.lower(), field)
            field.valueChanged.connect(self.refresh)
        self.cut = QSpinBox()
        self.cut.setRange(1, 99)
        self.cut.setValue(50)
        self.cut.setSuffix(" %")
        form.addRow("Posición del corte", self.cut)
        self.manga = QCheckBox("Mitad derecha primero (manga)")
        form.addRow(self.manga)
        preview = QVBoxLayout()
        body.addLayout(preview)
        self.caption = QLabel()
        preview.addWidget(self.caption)
        self.images = []
        row = QHBoxLayout()
        preview.addLayout(row)
        for _ in range(2):
            column = QVBoxLayout()
            row.addLayout(column)
            label, image = QLabel(), QLabel()
            for widget in (label, image):
                widget.setAlignment(Qt.AlignCenter)
                column.addWidget(widget)
            self.images.append((label, image))
        nav = QHBoxLayout()
        preview.addLayout(nav)
        self.prev, self.next = QPushButton("‹ Anterior"), QPushButton("Siguiente ›")
        nav.addWidget(self.prev)
        nav.addWidget(self.next)
        self.prev.clicked.connect(lambda: self.step(-1))
        self.next.clicked.connect(lambda: self.step(1))
        self.buttons = QDialogButtonBox(QDialogButtonBox.Apply | QDialogButtonBox.Cancel)
        self.apply = self.buttons.button(QDialogButtonBox.Apply)
        self.apply.setText("Aplicar")
        self.apply.clicked.connect(self.accept)
        self.buttons.button(QDialogButtonBox.Cancel).setText("Cancelar")
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        for signal in (self.mode.currentIndexChanged, self.scope.currentIndexChanged,
                       self.ranges.textChanged, self.cut.valueChanged, self.manga.toggled):
            signal.connect(self.refresh)
        self.refresh()

    def areas(self):
        return regions([field.value() for field in self.margins], self.cut.value(),
                       bool(self.mode.currentIndex()), self.manga.isChecked())

    def step(self, direction):
        self.current = self.targets[self.targets.index(self.current) + direction]
        self.refresh()

    def refresh(self):
        count = len(self.doc)
        scope = self.scope.currentIndex()
        split = bool(self.mode.currentIndex())
        self.cut.setEnabled(split)
        self.manga.setEnabled(split)
        self.ranges.setVisible(scope == 4)
        try:
            if scope == 0:
                self.targets = self.selected
            elif scope == 4:
                self.targets = sorted(page_range(self.ranges.text(), count))
            else:
                self.targets = range(int(scope == 3), count, 1 if scope == 1 else 2)
            if not self.targets:
                raise ValueError("No hay páginas en esta selección.")
            if self.current not in self.targets:
                self.current = self.targets[0]
            if self.current != self.cached_index:
                with closing(self.doc[self.current]) as page:
                    self.image, _ = render_page(page, min(1.5, 760/max(page.get_size())))
                self.cached_index = self.current
            areas = self.areas()
            for slot, (label, image) in enumerate(self.images):
                visible = slot < len(areas)
                label.setVisible(visible)
                image.setVisible(visible)
                if visible:
                    l, t, r, b = areas[slot]
                    w, h = self.image.width(), self.image.height()
                    x, y = min(w-1, round(l*w)), min(h-1, round(t*h))
                    part = self.image.copy(x, y, max(1, round(r*w)-x), max(1, round(b*h)-y))
                    image.setPixmap(QPixmap.fromImage(part).scaled(
                        180 if split else 370, 270, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                    side = "derecha" if (slot == 0) == self.manga.isChecked() else "izquierda"
                    label.setText(f"{slot+1} · {side}" if split else "Resultado")
            self.caption.setText(f"Vista previa · Página {self.current+1} · {len(self.targets)} seleccionada(s)")
            self.prev.setEnabled(self.current != self.targets[0])
            self.next.setEnabled(self.current != self.targets[-1])
            self.apply.setEnabled(split or any(field.value() for field in self.margins))
        except (ValueError, pdfium.PdfiumError) as exc:
            self.caption.setText(str(exc))
            for label, image in self.images:
                label.hide()
                image.hide()
            for button in (self.prev, self.next, self.apply):
                button.setEnabled(False)
