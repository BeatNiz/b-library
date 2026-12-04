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
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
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
        if self.path.suffix.lower() in (".cbr", ".cbz", ".cbt", ".cb7", ".epub", ".fb2"):
            review = buttons.addButton("Comparar con el archivo…", QDialogButtonBox.ActionRole)
            review.clicked.connect(self.review_metadata)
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

    def review_metadata(self):
        from embedded_metadata import read_fields

        current = self.form_fields()
        incoming = read_fields(self.path)
        keys = [key for key in BIB_FIELDS if incoming.get(key) and incoming[key] != current[key]]
        if not keys:
            message = ("La ficha coincide con los datos disponibles en el archivo." if incoming
                       else "No se encontraron metadatos legibles en el archivo.")
            QMessageBox.information(self, "Comparar ficha", message)
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Comparar ficha con el archivo")
        dialog.resize(690, 360)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("Marca los campos que quieres incorporar a la ficha."))
        table = QTableWidget(len(keys), 3)
        table.setHorizontalHeaderLabels(["Campo", "Ficha actual", "Archivo"])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.verticalHeader().hide()
        layout.addWidget(table)
        for row, key in enumerate(keys):
            for column, text in enumerate((BIB_FIELDS[key], current[key], incoming[key])):
                item = QTableWidgetItem(text)
                item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                item.setToolTip(text)
                if column == 0:
                    item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                    item.setCheckState(Qt.Unchecked if current[key] else Qt.Checked)
                table.setItem(row, column, item)
        actions = QDialogButtonBox()
        actions.addButton("Incorporar selección", QDialogButtonBox.AcceptRole)
        actions.addButton("Cancelar", QDialogButtonBox.RejectRole)
        actions.accepted.connect(dialog.accept)
        actions.rejected.connect(dialog.reject)
        layout.addWidget(actions)
        if dialog.exec() == QDialog.Accepted:
            for row, key in enumerate(keys):
                if table.item(row, 0).checkState() != Qt.Checked:
                    continue
                editor = self.inputs[key]
                if key == "work_type":
                    editor.setCurrentText(incoming[key])
                elif key == "notes":
                    editor.setPlainText(incoming[key])
                else:
                    editor.setText(incoming[key])

    def form_fields(self):
        fields = {}
        for key, editor in self.inputs.items():
            if key == "work_type":
                fields[key] = WORK_TYPES[editor.currentIndex()]
            elif key == "notes":
                fields[key] = editor.toPlainText().strip()
            else:
                fields[key] = editor.text().strip()
        return fields

    def accept(self):
        fields = self.form_fields()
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
