"""File types offered by B-Library in Windows Default Apps, per user."""

import ctypes
import os
import sys
from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QGridLayout, QLabel, QMessageBox, QVBoxLayout,
)

from books import COMIC_TYPES, EBOOK_TYPES
from theme import ASSETS

if sys.platform == "win32":
    import winreg

APP = "B-Library"
BASE = r"Software\BeatNiz\BLibrary\Astro"
CAPABILITIES = BASE + r"\Capabilities"
CLASSES = r"Software\Classes"
GROUPS = (
    ("Cómics y manga", "Comic", "Archivo de historieta", "document-icon.ico", sorted(COMIC_TYPES)),
    ("Libros electrónicos y texto", "Ebook", "Libro electrónico", "document-icon.ico", sorted(EBOOK_TYPES)),
    ("Documentos", "PDF", "Documento PDF", "pdf-icon.ico", [".pdf"]),
)


def open_command():
    exe = Path(sys.executable).resolve()
    if getattr(sys, "frozen", False):
        return f'"{exe}" "%1"'
    pythonw = exe.with_name("pythonw.exe")
    script = Path(__file__).with_name("reader.py").resolve()
    return f'"{pythonw if pythonw.exists() else exe}" "{script}" "%1"'


def read_value(key, name):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
            return winreg.QueryValueEx(handle, name)[0]
    except FileNotFoundError:
        return None


def write_value(key, name, value):
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as handle:
        kind = winreg.REG_NONE if isinstance(value, bytes) else winreg.REG_SZ
        winreg.SetValueEx(handle, name, 0, kind, value)


def discard_value(key, name):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as handle:
            winreg.DeleteValue(handle, name)
    except FileNotFoundError:
        pass


def prog_id(kind):
    return "BeatNiz.BLibrary.Astro." + kind


def registered_formats():
    return {
        ext for _, kind, _, _, extensions in GROUPS for ext in extensions
        if read_value(CAPABILITIES + r"\FileAssociations", ext) == prog_id(kind)
    }


def register_formats(selected):
    mapping = CAPABILITIES + r"\FileAssociations"
    command = open_command()
    if selected:
        write_value(CAPABILITIES, "ApplicationName", APP)
        write_value(CAPABILITIES, "ApplicationDescription", "Lector de cómics, libros y PDF")
        icon = Path(sys.executable) if getattr(sys, "frozen", False) else ASSETS / "reader.ico"
        write_value(CAPABILITIES, "ApplicationIcon", f'"{icon}",0')
    for _, kind, description, icon, extensions in GROUPS:
        identity = prog_id(kind)
        cls = CLASSES + "\\" + identity
        if selected.intersection(extensions):
            write_value(cls, "", description)
            write_value(cls + r"\Application", "ApplicationName", APP)
            write_value(cls + r"\DefaultIcon", "", f'"{ASSETS / icon}",0')
            write_value(cls + r"\shell\open\command", "", command)
        for ext in extensions:
            offered = CLASSES + "\\" + ext + r"\OpenWithProgids"
            if ext in selected:
                write_value(mapping, ext, identity)
                write_value(offered, identity, b"")
            else:
                if read_value(mapping, ext) == identity:
                    discard_value(mapping, ext)
                discard_value(offered, identity)
    apps = r"Software\RegisteredApplications"
    if selected:
        write_value(apps, APP, CAPABILITIES)
    elif read_value(apps, APP) == CAPABILITIES:
        discard_value(apps, APP)
    ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x1000, None, None)


def open_defaults(selected):
    uri = "ms-settings:defaultapps"
    if selected and sys.getwindowsversion().build >= 22000:
        uri += "?registeredAppUser=B-Library"
    os.startfile(uri)


class AssociationDialog(QDialog):
    def __init__(self, parent, first_run):
        super().__init__(parent)
        self.setWindowTitle("Vincular formatos con B-Library")
        self.setMinimumWidth(380)
        layout = QVBoxLayout(self)
        title = QLabel("¿Qué archivos quieres abrir con B-Library?")
        title.setObjectName("section")
        layout.addWidget(title)
        info = QLabel("Un doble clic en un archivo vinculado abre el visor. Si abres B-Library desde su icono, verás tu biblioteca.")
        info.setWordWrap(True)
        layout.addWidget(info)
        registered = registered_formats()
        self.boxes = {}
        for label, _, _, _, extensions in GROUPS:
            layout.addSpacing(6)
            layout.addWidget(QLabel(label))
            row = QGridLayout()
            layout.addLayout(row)
            for column, ext in enumerate(extensions):
                box = QCheckBox(ext[1:].upper())
                box.setChecked(ext in registered)
                self.boxes[ext] = box
                row.addWidget(box, 0, column)
            row.setColumnStretch(len(extensions), 1)
        hint = QLabel("Al guardar, podrás confirmar la aplicación predeterminada para cada formato en Windows. Puedes volver aquí desde Ajustes.")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        buttons = QDialogButtonBox()
        save = buttons.addButton("Guardar y abrir Windows", QDialogButtonBox.AcceptRole)
        save.setObjectName("primary")
        buttons.addButton("Omitir" if first_run else "Cancelar", QDialogButtonBox.RejectRole)
        def update_button():
            save.setEnabled(bool(registered) or any(box.isChecked() for box in self.boxes.values()))
        for box in self.boxes.values():
            box.toggled.connect(update_button)
        update_button()
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def accept(self):
        selected = {ext for ext, box in self.boxes.items() if box.isChecked()}
        try:
            register_formats(selected)
        except OSError as exc:
            QMessageBox.warning(self, "No se pudieron guardar los formatos", str(exc))
            return
        try:
            open_defaults(selected)
        except OSError:
            QMessageBox.information(self, APP, "Abre Configuración de Windows → Aplicaciones → Aplicaciones predeterminadas para confirmar tus preferencias.")
        super().accept()


def configure_associations(parent, *, first_run=False):
    if sys.platform != "win32":
        return
    try:
        if first_run and read_value(BASE, "AssistantCommand") == open_command():
            return
        AssociationDialog(parent, first_run).exec()
        if first_run:
            write_value(BASE, "AssistantCommand", open_command())
    except OSError as exc:
        QMessageBox.warning(parent, "Asociaciones de archivos", str(exc))
