"""Named library-wide filters for Mi colección."""

from typing import NamedTuple

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit,
)

from catalog import CATALOG_FORMATS, STATES, WORK_TYPES


class Rules(NamedTuple):
    query: str = ""
    work_type: str = ""
    format: str = ""
    state: int = -1
    favorite: bool = False

    series_title: str = ""
    authors: str = ""
    publisher: str = ""

    def description(self):
        return " · ".join(filter(None, (
            self.series_title, self.authors, self.publisher, self.query, self.work_type, self.format.lstrip(".").upper(),
            STATES[self.state] if self.state >= 0 else "", "Favoritos" if self.favorite else "",
        ))) or "Todos los títulos"


class SmartCollectionDialog(QDialog):
    def __init__(self, parent, name, rules, names):
        super().__init__(parent)
        self.setWindowTitle("Editar colección inteligente" if name else "Nueva colección inteligente")
        layout = QFormLayout(self)
        self.name = QLineEdit(name)
        self.name.setPlaceholderText("Por ejemplo, Manga pendiente")
        layout.addRow("Nombre", self.name)
        help_text = QLabel("Se incluirán los títulos de toda la biblioteca que cumplan todos estos criterios.")
        help_text.setWordWrap(True)
        layout.addRow(help_text)
        self.query = QLineEdit(rules.query)
        layout.addRow("Buscar en el título", self.query)
        self.series = QLineEdit(rules.series_title)
        self.authors = QLineEdit(rules.authors)
        self.publisher = QLineEdit(rules.publisher)
        layout.addRow("Serie", self.series)
        layout.addRow("Autoría", self.authors)
        layout.addRow("Editorial", self.publisher)
        self.kind = QComboBox()
        self.kind.addItems(["Cualquiera", *WORK_TYPES[1:]])
        self.kind.setCurrentIndex(WORK_TYPES.index(rules.work_type))
        layout.addRow("Tipo de obra", self.kind)
        self.format = QComboBox()
        self.format.addItem("Cualquiera", "")
        for fmt in sorted(CATALOG_FORMATS):
            self.format.addItem(fmt[1:].upper(), fmt)
        self.format.setCurrentIndex(self.format.findData(rules.format))
        layout.addRow("Formato", self.format)
        self.state = QComboBox()
        self.state.addItems(["Cualquiera", *STATES])
        self.state.setCurrentIndex(rules.state + 1)
        layout.addRow("Estado de lectura", self.state)
        self.favorite = QCheckBox("Solo favoritos")
        self.favorite.setChecked(bool(rules.favorite))
        layout.addRow(self.favorite)
        self.error = QLabel()
        layout.addRow(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        save = buttons.button(QDialogButtonBox.Save)
        save.setText("Guardar")
        buttons.button(QDialogButtonBox.Cancel).setText("Cancelar")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)
        taken = {n.casefold() for n in names if n != name}

        def check_name(text):
            duplicate = text.strip().casefold() in taken
            self.error.setText("Ya existe una colección con ese nombre." if duplicate else "")
            self.error.setVisible(duplicate)
            save.setEnabled(bool(text.strip()) and not duplicate)

        self.name.textChanged.connect(check_name)
        check_name(name)

    def rules(self):
        return Rules(self.query.text().strip(), WORK_TYPES[self.kind.currentIndex()],
                     self.format.currentData(), self.state.currentIndex() - 1,
                     self.favorite.isChecked(), self.series.text().strip(),
                     self.authors.text().strip(), self.publisher.text().strip())
