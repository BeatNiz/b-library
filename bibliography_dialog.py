"""Bibliographic record and reading position for one library entry."""

import sqlite3
from contextlib import closing
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from books import Book
from catalog import BIB_FIELDS, STATES, WORK_TYPES


class BibliographyDialog(QDialog):
    def __init__(self, catalog, path, parent=None):
        super().__init__(parent)
        self.catalog = catalog
        self.path = Path(path)
        fields, state, page = catalog.bibliography(path)
        self.setWindowTitle("Ficha bibliográfica")
        self.resize(510, 435)
        layout = QVBoxLayout(self)
        source = QLabel(self.path.name)
        source.setTextFormat(Qt.PlainText)
        source.setToolTip(str(self.path))
        source.setWordWrap(True)
        layout.addWidget(source)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        self.inputs = {}
        work = self.add_tab("Obra")
        edition = self.add_tab("Publicación")
        for key in BIB_FIELDS:
            if key == "work_type":
                editor = QComboBox()
                editor.addItems(["Sin especificar", *WORK_TYPES[1:]])
                editor.setCurrentIndex(WORK_TYPES.index(fields[key]))
            elif key == "notes":
                editor = QPlainTextEdit(fields[key])
                editor.setMaximumHeight(75)
            else:
                editor = QLineEdit(fields[key])
            self.inputs[key] = editor
            form = (
                work
                if key in ("title", "work_type", "authors", "artists", "series_title", "volume")
                else edition
            )
            form.addRow(BIB_FIELDS[key], editor)
        self.inputs["title"].setPlaceholderText(self.path.stem)
        self.inputs["publication_date"].setPlaceholderText("AAAA, AAAA-MM o AAAA-MM-DD")

        reading = self.add_tab("Lectura")
        self.state = QComboBox()
        self.state.addItems(STATES)
        self.state.setCurrentIndex(state)
        reading.addRow("Estado de lectura", self.state)
        self.page = QSpinBox()
        try:
            with closing(Book(path)) as book:
                total = book.count
        except Exception:
            # Offline and unreadable books still have editable catalog records.
            total = None
        self.page.setRange(0, min(total or 2147483647, 2147483647))
        self.page.setSpecialValueText("Sin registrar")
        if total:
            self.page.setSuffix(f" de {total}")
        self.page.setValue(page)
        self.initial_page = self.page.value()
        self.saved_page = page
        reading.addRow("Leído hasta la página", self.page)
        hint = QLabel("El lector retomará el archivo en la página indicada.")
        hint.setWordWrap(True)
        reading.addRow(hint)
        self.state.currentIndexChanged.connect(self.state_changed)
        self.page.valueChanged.connect(self.page_changed)
        buttons = QDialogButtonBox()
        buttons.addButton("Guardar", QDialogButtonBox.AcceptRole).setObjectName("primary")
        buttons.addButton("Cancelar", QDialogButtonBox.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.inputs["title"].setFocus()

    def add_tab(self, name):
        tab = QWidget()
        form = QFormLayout(tab)
        form.setContentsMargins(16, 16, 16, 16)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.tabs.addTab(tab, name)
        return form

    def state_changed(self, state):
        if state == 0:
            self.page.setValue(0)

    def page_changed(self, page):
        if not page:
            self.state.setCurrentIndex(0)
        elif not self.state.currentIndex():
            self.state.setCurrentIndex(1)

    def accept(self):
        fields = {}
        for key, editor in self.inputs.items():
            if key == "work_type":
                fields[key] = WORK_TYPES[editor.currentIndex()]
            elif key == "notes":
                fields[key] = editor.toPlainText().strip()
            else:
                fields[key] = editor.text().strip()
        page = self.saved_page if self.page.value() == self.initial_page else self.page.value()
        try:
            self.catalog.save_bibliography(self.path, fields, self.state.currentIndex(), page)
        except (ValueError, sqlite3.Error) as exc:
            if isinstance(exc, ValueError) and "fecha" in str(exc):
                self.tabs.setCurrentIndex(1)
                self.inputs["publication_date"].setFocus()
            QMessageBox.warning(self, "Ficha bibliográfica", str(exc))
            return
        super().accept()
