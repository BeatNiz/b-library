"""Preferences for applying marks to virtual folders."""

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QVBoxLayout,
)

FOLDER_MARKS = {"favorite": "Favoritos", "is_read": "Leído"}


def includes_contents(settings, mark):
    return settings.value("folders/recursive/" + mark, mark == "is_read", type=bool)


class SettingsDialog(QDialog):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("Ajustes")
        layout = QVBoxLayout(self)
        title = QLabel("Marcas de carpetas")
        title.setObjectName("section")
        layout.addWidget(title)
        hint = QLabel("Elige a qué se aplica cada marca al activar o desactivar su icono.")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        form = QFormLayout()
        layout.addLayout(form)
        self.choices = {}
        for key, label in FOLDER_MARKS.items():
            combo = QComboBox()
            combo.addItems(["Solo la carpeta", "Carpeta, subcarpetas y archivos"])
            combo.setCurrentIndex(int(includes_contents(settings, key)))
            form.addRow(label, combo)
            self.choices[key] = combo
        note = QLabel(
            "Al quitar la marca de leído a un archivo, su lectura vuelve a la primera página."
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        buttons = QDialogButtonBox()
        buttons.addButton("Guardar", QDialogButtonBox.AcceptRole).setObjectName("primary")
        buttons.addButton("Cancelar", QDialogButtonBox.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def accept(self):
        for key, combo in self.choices.items():
            self.settings.setValue("folders/recursive/" + key, bool(combo.currentIndex()))
        super().accept()
