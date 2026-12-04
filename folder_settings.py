"""Preferences for applying marks to virtual folders."""

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

import sys

from theme import THEMES, ASSETS, active_theme
from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap

FOLDER_MARKS = {"favorite": "Favoritos", "is_read": "Leído"}


def includes_contents(settings, mark):
    return settings.value("folders/recursive/" + mark, mark == "is_read", type=bool)


class SettingsDialog(QDialog):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.tutorial_requested = False
        self.setWindowTitle("Ajustes")
        layout = QVBoxLayout(self)
        heading = QLabel("Apariencia")
        heading.setObjectName("section")
        layout.addWidget(heading)
        self.theme = QComboBox()
        self.theme.setAccessibleName("Tema de la biblioteca")
        for key, (name, *_assets) in THEMES.items():
            self.theme.addItem(name, key)
        self.theme.setCurrentIndex(self.theme.findData(active_theme()))
        layout.addWidget(self.theme)
        self.preview = QLabel()
        self.preview.setFixedSize(360, 95)
        self.preview.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.preview)
        self.theme.currentIndexChanged.connect(self.show_preview)
        self.show_preview()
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
        if sys.platform == "win32":
            from file_associations import configure_associations
            formats = QPushButton("Formatos asociados…")
            formats.clicked.connect(lambda: configure_associations(self))
            layout.addWidget(formats)
        help_title = QLabel("Tutorial guiado")
        help_title.setObjectName("section")
        layout.addWidget(help_title)
        self.replay = QPushButton("Ver tutorial guiado")
        self.replay.clicked.connect(self.request_tutorial)
        layout.addWidget(self.replay)
        for combo in self.choices.values():
            combo.currentIndexChanged.connect(self.update_tutorial_button)
        buttons = QDialogButtonBox()
        buttons.addButton("Guardar", QDialogButtonBox.AcceptRole).setObjectName("primary")
        buttons.addButton("Cancelar", QDialogButtonBox.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def show_preview(self):
        art = QPixmap(str(ASSETS / THEMES[self.theme.currentData()][1]))
        self.preview.setPixmap(art.scaled(self.preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def update_tutorial_button(self):
        changed = any(bool(combo.currentIndex()) != includes_contents(self.settings, key)
                      for key, combo in self.choices.items())
        self.replay.setText("Guardar y ver tutorial" if changed else "Ver tutorial guiado")

    def request_tutorial(self):
        self.tutorial_requested = True
        self.accept()

    def accept(self):
        for key, combo in self.choices.items():
            self.settings.setValue("folders/recursive/" + key, bool(combo.currentIndex()))
        self.settings.setValue("appearance/theme", self.theme.currentData())
        super().accept()
