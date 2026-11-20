"""Human-readable collection lists grouped by virtual folder."""

from pathlib import Path

from PySide6.QtCore import QIODevice, QSaveFile
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from catalog import BIB_FIELDS, STATES, completion_text, volume_key

LIST_FIELDS = {
    **BIB_FIELDS,
    "read_state": "Estado de lectura",
    "page": "Leído hasta la página",
    "completed_at": "Fecha de finalización",
}


def collection_records(db):
    """Take one catalog snapshot so the preview and saved file match."""
    rows = db.execute(
        f"SELECT f.shelf,f.path,CASE WHEN s.is_series=1 THEN f.volume_order END,"
        f"f.read_state,r.page,f.completed_at,{','.join('f.' + key for key in BIB_FIELDS)} "
        "FROM library_files f LEFT JOIN recent r ON f.path=r.path "
        "LEFT JOIN shelves s ON s.name=f.shelf"
    )
    records = []
    for shelf, path, position, state, page, completed_at, *metadata in rows:
        fields = dict(zip(BIB_FIELDS, metadata))
        fields["read_state"] = STATES[state]
        fields["page"] = str(page + 1) if state and page is not None else ""
        fields["completed_at"] = completion_text(completed_at)
        folder = tuple(shelf.split("/")) if shelf else ()
        records.append((folder, path, position, fields))
    records.sort(
        key=lambda r: (
            tuple((part.casefold(), part) for part in r[0]),
            volume_key((r[1], r[2]), r[3]["title"]),
        )
    )
    return records


def listing_lines(records, selected):
    previous = ()
    for folder, path, _, fields in records:
        for depth, part in enumerate(folder):
            if previous[: depth + 1] != folder[: depth + 1]:
                yield "    " * depth + part + "/"
        indent = "    " * len(folder)
        yield indent + Path(path).name
        for key in selected:
            value = fields[key] or "Sin registrar"
            first, *rest = value.splitlines() or [""]
            yield f"{indent}    {LIST_FIELDS[key]}: {first}"
            for line in rest:
                yield indent + "        " + line
        previous = folder


def save_listing(path, lines):
    path = Path(path)
    if path.suffix.lower() != ".txt":
        raise ValueError("Elige un archivo con extensión .txt.")
    output = QSaveFile(str(path))
    if not output.open(QIODevice.WriteOnly):
        raise OSError(output.errorString())
    for line in lines:
        data = (line + "\r\n").encode("utf-8")
        if output.write(data) != len(data):
            output.cancelWriting()
            raise OSError(output.errorString())
    if not output.commit():
        raise OSError(output.errorString())


class ListingDialog(QDialog):
    def __init__(self, records, parent=None):
        super().__init__(parent)
        self.records = records
        self.setWindowTitle("Exportar listado de la colección")
        self.resize(620, 510)
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        layout.addLayout(controls)
        controls.addWidget(QLabel("Contenido"))
        self.mode = QComboBox()
        self.mode.addItems(
            ["Solo nombres de archivo", "Ficha bibliográfica completa", "Elegir campos…"]
        )
        controls.addWidget(self.mode, 1)

        self.field_panel = QWidget()
        grid = QGridLayout(self.field_panel)
        grid.setContentsMargins(0, 0, 0, 0)
        self.checks = {}
        for i, (key, label) in enumerate(LIST_FIELDS.items()):
            check = QCheckBox(label)
            check.setChecked(key in {"title", "authors", "publisher"})
            self.checks[key] = check
            grid.addWidget(check, i // 3, i % 3)
            check.toggled.connect(self.refresh)
        layout.addWidget(self.field_panel)

        count = len(records)
        layout.addWidget(
            QLabel(f"Vista previa · {count} {'archivo' if count == 1 else 'archivos'}")
        )
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setAccessibleName("Vista previa del listado")
        layout.addWidget(self.preview, 1)
        buttons = QDialogButtonBox()
        save = buttons.addButton("Exportar…", QDialogButtonBox.AcceptRole)
        save.setObjectName("primary")
        save.setEnabled(bool(count))
        buttons.addButton("Cancelar", QDialogButtonBox.RejectRole)
        buttons.accepted.connect(self.export)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.mode.currentIndexChanged.connect(self.refresh)
        self.refresh()

    def selected_fields(self):
        if self.mode.currentIndex() == 1:
            return list(LIST_FIELDS)
        if self.mode.currentIndex() == 2:
            return [key for key, check in self.checks.items() if check.isChecked()]
        return []

    def refresh(self):
        self.field_panel.setVisible(self.mode.currentIndex() == 2)
        if not self.records:
            self.preview.setPlainText("Tu colección aún no contiene archivos.")
            return
        lines = []
        size = 0
        for line in listing_lines(self.records, self.selected_fields()):
            if len(lines) >= 200 or size + len(line) > 16000:
                if len(lines) < 200 and size < 16000:
                    lines.append(line[: 16000 - size])
                lines.append("… Vista previa parcial. El archivo incluirá todo el listado.")
                break
            lines.append(line)
            size += len(line) + 1
        self.preview.setPlainText("\n".join(lines))

    def export(self):
        chooser = QFileDialog(self, "Exportar listado")
        chooser.setAcceptMode(QFileDialog.AcceptSave)
        chooser.setNameFilter("Documento de texto (*.txt)")
        chooser.setDefaultSuffix("txt")
        chooser.selectFile("Mi colección.txt")
        if chooser.exec() != QDialog.Accepted:
            return
        try:
            save_listing(
                chooser.selectedFiles()[0], listing_lines(self.records, self.selected_fields())
            )
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "No se pudo exportar el listado", str(exc))
            return
        self.accept()
