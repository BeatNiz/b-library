"""Conversor de páginas de imagen para la biblioteca."""

from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout,
    QHeaderView, QLabel, QMessageBox, QProgressBar, QPushButton, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

from conversion import INPUT_TYPES, ConversionCancelled, collect_images, convert
from theme import glyph


class ExportJob(QThread):
    advanced = Signal(int)

    def __init__(self, paths, target, parent):
        super().__init__(parent)
        self.paths = paths
        self.target = target
        self.result = ""

    def run(self):
        try:
            convert(self.paths, self.target, self.advanced.emit, self.isInterruptionRequested)
        except ConversionCancelled:
            self.result = "Cancelado"
        except Exception as exc:
            self.result = str(exc)


class ImageConverter(QWidget):
    def __init__(self):
        super().__init__()
        self.job = None
        layout = QVBoxLayout(self)
        header = QFrame()
        header.setObjectName("converterHeader")
        intro = QVBoxLayout(header)
        title = QLabel("Conversor de imágenes")
        title.setObjectName("section")
        intro.addWidget(title)
        intro.addWidget(QLabel("Añade o arrastra imágenes y carpetas en el orden que quieras leerlas."))
        layout.addWidget(header)
        self.inputs = QWidget()
        controls = QHBoxLayout(self.inputs)
        controls.setContentsMargins(0, 0, 0, 0)
        add_files = QPushButton("Añadir imágenes…")
        add_files.clicked.connect(self.pick)
        add_folder = QPushButton("Añadir carpeta…")
        add_folder.setIcon(glyph("folder"))
        add_folder.clicked.connect(self.pick_folder)
        self.recursive = QCheckBox("Incluir subcarpetas")
        self.recursive.setChecked(True)
        for widget in (add_files, add_folder, self.recursive):
            controls.addWidget(widget)
        controls.addStretch()
        layout.addWidget(self.inputs)

        self.pages = QTreeWidget()
        self.pages.setRootIsDecorated(False)
        self.pages.setAlternatingRowColors(True)
        self.pages.setHeaderLabels(["Página", "Archivo", "Carpeta de origen"])
        self.pages.header().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.pages.header().setSectionResizeMode(1, QHeaderView.Interactive)
        self.pages.setColumnWidth(1, 235)
        self.pages.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.pages.setAccessibleName("Páginas en orden de lectura")
        self.pages.itemSelectionChanged.connect(self.sync)
        layout.addWidget(self.pages, 1)
        arrange = QHBoxLayout()
        self.count = QLabel()
        arrange.addWidget(self.count)
        arrange.addStretch()
        self.up = QPushButton("Subir")
        self.down = QPushButton("Bajar")
        self.remove = QPushButton("Quitar")
        self.up.clicked.connect(lambda: self.move(-1))
        self.down.clicked.connect(lambda: self.move(1))
        self.remove.clicked.connect(self.remove_selected)
        for widget in (self.up, self.down, self.remove):
            arrange.addWidget(widget)
        layout.addLayout(arrange)

        output = QHBoxLayout()
        label = QLabel("Formato de salida")
        self.format = QComboBox()
        label.setBuddy(self.format)
        self.format.addItems(["CBZ", "CBR", "PDF"])
        self.export = QPushButton("Crear archivo…")
        self.export.setObjectName("primary")
        self.export.clicked.connect(self.choose_target)
        self.progress = QProgressBar()
        self.cancel = QPushButton("Cancelar")
        self.cancel.clicked.connect(self.stop)
        for widget in (label, self.format, self.export, self.progress, self.cancel):
            output.addWidget(widget)
        output.addStretch()
        layout.addLayout(output)
        self.status = QLabel()
        self.status.setObjectName("caption")
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.status)
        self.sync()

    def pick(self):
        if self.job:
            return
        patterns = " ".join("*" + ext for ext in sorted(INPUT_TYPES))
        files, _ = QFileDialog.getOpenFileNames(self, "Añadir imágenes", "", f"Imágenes ({patterns})")
        if files:
            self.add_paths(files)

    def pick_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Añadir carpeta de imágenes")
        if folder:
            self.add_paths([folder])

    def paths(self):
        return [self.pages.topLevelItem(i).data(1, Qt.UserRole)
                for i in range(self.pages.topLevelItemCount())]

    def add_paths(self, paths):
        if self.job:
            return
        try:
            found = collect_images(paths, self.recursive.isChecked())
        except OSError as exc:
            QMessageBox.warning(self, "Añadir imágenes", str(exc))
            return
        existing = set(map(Path, self.paths()))
        new = [path for path in found if path not in existing]
        for path in new:
            item = QTreeWidgetItem([str(self.pages.topLevelItemCount() + 1), path.name, str(path.parent)])
            item.setData(1, Qt.UserRole, str(path))
            item.setToolTip(1, str(path))
            self.pages.addTopLevelItem(item)
        self.status.setText("" if new else ("Las imágenes ya están en la lista." if found
                                             else "No se encontraron imágenes compatibles."))
        self.sync()

    def sync(self):
        busy = self.job is not None
        n = self.pages.topLevelItemCount()
        selected = self.pages.selectedItems()
        row = self.pages.indexOfTopLevelItem(selected[0]) if len(selected) == 1 else -1
        self.count.setText(f"{n} página" if n == 1 else f"{n} páginas")
        self.up.setEnabled(not busy and row > 0)
        self.down.setEnabled(not busy and 0 <= row < n - 1)
        self.remove.setEnabled(not busy and bool(selected))
        self.inputs.setEnabled(not busy)
        self.format.setEnabled(not busy)
        self.export.setEnabled(not busy and n > 0)
        self.cancel.setVisible(busy)
        self.progress.setVisible(busy)

    def renumber(self):
        for i in range(self.pages.topLevelItemCount()):
            self.pages.topLevelItem(i).setText(0, str(i + 1))
        self.sync()

    def move(self, delta):
        selected = self.pages.selectedItems()
        if self.job or len(selected) != 1:
            return
        index = self.pages.indexOfTopLevelItem(selected[0])
        if 0 <= index + delta < self.pages.topLevelItemCount():
            item = self.pages.takeTopLevelItem(index)
            self.pages.insertTopLevelItem(index + delta, item)
            self.pages.setCurrentItem(item)
            self.renumber()

    def remove_selected(self):
        for item in self.pages.selectedItems():
            self.pages.takeTopLevelItem(self.pages.indexOfTopLevelItem(item))
        self.renumber()

    def choose_target(self):
        ext = self.format.currentText().lower()
        paths = self.paths()
        if self.job or not paths:
            return
        first = Path(paths[0]).parent
        dialog = QFileDialog(self, "Crear archivo", str(first / (first.name or "Cómic")),
                             f"{ext.upper()} (*.{ext})")
        dialog.setAcceptMode(QFileDialog.AcceptSave)
        dialog.setDefaultSuffix(ext)
        if dialog.exec():
            path = Path(dialog.selectedFiles()[0])
            if path.suffix.lower() != "." + ext:
                QMessageBox.warning(self, "Crear archivo", f"El nombre debe terminar en .{ext}.")
                return
            self.start_export(path)

    def start_export(self, path):
        if self.job:
            return
        paths = self.paths()
        self.job = ExportJob(paths, path, self)
        self.progress.setRange(0, len(paths))
        self.progress.setValue(0)
        self.cancel.setEnabled(True)
        self.status.setText(f"Creando {path.name}…")
        self.sync()
        self.job.advanced.connect(self.progress.setValue)
        self.job.finished.connect(self.export_finished)
        self.job.start()

    def stop(self):
        if self.job:
            self.job.requestInterruption()
            self.cancel.setEnabled(False)

    def release(self):
        if self.job:
            self.stop()
            self.job.wait()

    def export_finished(self):
        result, target = self.job.result, self.job.target
        self.job.deleteLater()
        self.job = None
        self.sync()
        if result == "Cancelado":
            self.status.setText("Conversión cancelada.")
        elif result:
            self.status.setText("No se pudo crear el archivo.")
            QMessageBox.warning(self, "Conversión interrumpida", result)
        else:
            self.status.setText(f"Archivo creado en {target}")
