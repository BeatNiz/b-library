"""Editable free-text annotations and native AcroForm controls for PE."""

import ctypes as ct
from contextlib import contextmanager
from dataclasses import dataclass

import pypdfium2.raw as raw
from PySide6.QtGui import QFont, QPainterPath, QTextLayout, QTextOption
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QRadioButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)


CHECKBOX = raw.FPDF_FORMFIELD_CHECKBOX
RADIO = raw.FPDF_FORMFIELD_RADIOBUTTON
COMBO = raw.FPDF_FORMFIELD_COMBOBOX
LIST = raw.FPDF_FORMFIELD_LISTBOX
TEXT = raw.FPDF_FORMFIELD_TEXTFIELD


def wide(text):
    return ct.cast(
        ct.create_string_buffer((text + "\0").encode("utf-16-le")), raw.FPDF_WIDESTRING
    )


def string(getter, *args):
    size = getter(*args, None, 0)
    if size < 2:
        return ""
    buf = (raw.FPDF_WCHAR * (size // 2))()
    getter(*args, buf, size)
    return bytes(buf).decode("utf-16-le", "replace").rstrip("\0")


@contextmanager
def annotation(page, index):
    handle = raw.FPDFPage_GetAnnot(page, index)
    try:
        yield handle
    finally:
        if handle:
            raw.FPDFPage_CloseAnnot(handle)


def bounds(handle):
    rect = raw.FS_RECTF()
    if not raw.FPDFAnnot_GetRect(handle, rect):
        raise ValueError("No se pudo leer la posición del campo.")
    return rect.left, rect.bottom, rect.right, rect.top


def text_boxes(page):
    boxes = []
    for i in range(raw.FPDFPage_GetAnnotCount(page)):
        with annotation(page, i) as handle:
            if (
                raw.FPDFAnnot_GetSubtype(handle) == raw.FPDF_ANNOT_FREETEXT
                and string(raw.FPDFAnnot_GetStringValue, handle, b"BLibrary")
                == "TextBox"
            ):
                boxes.append(
                    (
                        i,
                        bounds(handle),
                        string(raw.FPDFAnnot_GetStringValue, handle, b"Contents"),
                    )
                )
    return boxes


def appearance(rect, text, rotation):
    # FreeText keeps its Unicode contents. A vector appearance lets other
    # viewers print and display the same glyphs without installing our fonts.
    l, b, r, t = rect
    w, h = (r - l, t - b) if rotation % 180 == 0 else (t - b, r - l)
    font = QFont("Segoe UI")
    font.setPixelSize(48)
    path = QPainterPath()
    y = 0
    for paragraph in text.split("\n"):
        utf16 = paragraph.encode("utf-16-le")
        layout = QTextLayout(paragraph, font)
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(option)
        layout.beginLayout()
        while (line := layout.createLine()).isValid():
            line.setLineWidth(max(4, (w - 4) * 4))
            y += line.height()
            path.addText(
                0,
                y - line.descent(),
                font,
                utf16[
                    2 * line.textStart() : 2 * (line.textStart() + line.textLength())
                ].decode("utf-16-le"),
            )
        layout.endLayout()
    factor = min(0.25, (h - 2) / max(1, y))

    def point(e):
        x, y = 1 + e.x * factor, 1 + e.y * factor
        a, c = {
            0: (l + x, t - y),
            90: (l + y, b + x),
            180: (r - x, b + y),
            270: (r - y, t - x),
        }[rotation]
        return f"{a:.4f} {c:.4f}"

    commands = ["q 0 g"]
    i = 0
    while i < path.elementCount():
        e = path.elementAt(i)
        if e.isCurveTo():
            commands.append(
                f"{point(e)} {point(path.elementAt(i+1))} {point(path.elementAt(i+2))} c"
            )
            i += 3
        else:
            commands.append(point(e) + (" m" if e.isMoveTo() else " l"))
            i += 1
    commands.append("f Q")
    return " ".join(commands)


def write_box(page, index, rect, text):
    handle = (
        raw.FPDFPage_CreateAnnot(page, raw.FPDF_ANNOT_FREETEXT)
        if index is None
        else raw.FPDFPage_GetAnnot(page, index)
    )
    if not handle:
        raise ValueError("No se pudo abrir la caja de texto.")
    try:
        l, b, r, t = rect
        if not (
            raw.FPDFAnnot_SetRect(handle, raw.FS_RECTF(l, t, r, b))
            and raw.FPDFAnnot_SetStringValue(handle, b"Contents", wide(text))
            and raw.FPDFAnnot_SetStringValue(handle, b"BLibrary", wide("TextBox"))
            and raw.FPDFAnnot_SetStringValue(handle, b"DA", wide("/Helv 12 Tf 0 g"))
            and raw.FPDFAnnot_SetFlags(handle, raw.FPDF_ANNOT_FLAG_PRINT)
            and raw.FPDFAnnot_SetAP(
                handle, 0, wide(appearance(rect, text, page.get_rotation()))
            )
        ):
            raise ValueError("No se pudo guardar la caja de texto.")
    finally:
        raw.FPDFPage_CloseAnnot(handle)


@dataclass
class Field:
    index: int
    name: str
    kind: int
    flags: int
    rect: tuple
    value: object
    options: list
    label: str


def fields(page, env):
    result = []
    if not env:
        return result
    for i in range(raw.FPDFPage_GetAnnotCount(page)):
        with annotation(page, i) as a:
            if raw.FPDFAnnot_GetSubtype(a) != raw.FPDF_ANNOT_WIDGET:
                continue
            kind = raw.FPDFAnnot_GetFormFieldType(env, a)
            flags = raw.FPDFAnnot_GetFormFieldFlags(env, a)
            if (
                kind not in (CHECKBOX, RADIO, COMBO, LIST, TEXT)
                or flags & raw.FPDF_FORMFLAG_READONLY
                or raw.FPDFAnnot_GetFlags(a)
                & (
                    raw.FPDF_ANNOT_FLAG_INVISIBLE
                    | raw.FPDF_ANNOT_FLAG_HIDDEN
                    | raw.FPDF_ANNOT_FLAG_NOVIEW
                )
            ):
                continue
            name = string(raw.FPDFAnnot_GetFormFieldName, env, a)
            label = (
                string(raw.FPDFAnnot_GetFormFieldAlternateName, env, a)
                or name
                or f"Campo {i+1}"
            )
            options = []
            if kind in (CHECKBOX, RADIO):
                value = bool(raw.FPDFAnnot_IsChecked(env, a))
                if kind == RADIO:
                    label += " · " + (
                        string(raw.FPDFAnnot_GetFormFieldExportValue, env, a)
                        or str(i + 1)
                    )
            elif kind in (COMBO, LIST):
                options = [
                    string(raw.FPDFAnnot_GetOptionLabel, env, a, j)
                    for j in range(raw.FPDFAnnot_GetOptionCount(env, a))
                ]
                value = tuple(
                    j
                    for j in range(len(options))
                    if raw.FPDFAnnot_IsOptionSelected(env, a, j)
                )
                if kind == COMBO and flags & raw.FPDF_FORMFLAG_CHOICE_EDIT:
                    value = string(raw.FPDFAnnot_GetFormFieldValue, env, a)
            else:
                value = string(raw.FPDFAnnot_GetFormFieldValue, env, a)
            result.append(Field(i, name, kind, flags, bounds(a), value, options, label))
    return result


class FieldsDialog(QDialog):
    def __init__(self, items, focus, parent):
        super().__init__(parent)
        self.setWindowTitle("Rellenar formulario · Página actual")
        self.resize(480, 360)
        outer = QVBoxLayout(self)
        area = QScrollArea()
        area.setWidgetResizable(True)
        outer.addWidget(area)
        body = QWidget()
        area.setWidget(body)
        layout = QFormLayout(body)
        self.items = []
        groups = {}
        for f in items:
            if f.kind in (CHECKBOX, RADIO):
                widget = QCheckBox() if f.kind == CHECKBOX else QRadioButton()
                if f.kind == RADIO:
                    if f.name not in groups:
                        groups[f.name] = QButtonGroup(self)
                    groups[f.name].addButton(widget)
                widget.setChecked(f.value)
                read = widget.isChecked
            elif f.kind == COMBO:
                widget = QComboBox()
                widget.addItems(f.options)
                if isinstance(f.value, str):
                    widget.setEditable(True)
                    widget.setCurrentText(f.value)
                    read = widget.currentText
                else:
                    widget.setCurrentIndex(f.value[0] if f.value else -1)
                    read = lambda w=widget: (
                        (w.currentIndex(),) if w.currentIndex() >= 0 else ()
                    )
            elif f.kind == LIST:
                widget = QListWidget()
                if f.flags & raw.FPDF_FORMFLAG_CHOICE_MULTI_SELECT:
                    widget.setSelectionMode(QListWidget.SelectionMode.MultiSelection)
                for j, name in enumerate(f.options):
                    QListWidgetItem(name, widget).setSelected(j in f.value)
                read = lambda w=widget: tuple(
                    sorted(w.row(item) for item in w.selectedItems())
                )
            elif f.flags & raw.FPDF_FORMFLAG_TEXT_MULTILINE:
                widget = QPlainTextEdit(f.value)
                widget.setTabChangesFocus(True)
                read = widget.toPlainText
            else:
                widget = QLineEdit(f.value)
                if f.flags & raw.FPDF_FORMFLAG_TEXT_PASSWORD:
                    widget.setEchoMode(QLineEdit.Password)
                read = widget.text
            widget.setAccessibleName(f.label)
            layout.addRow(f.label, widget)
            self.items.append((f, read))
            if f.index == focus:
                widget.setFocus()
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("Aplicar")
        buttons.button(QDialogButtonBox.Cancel).setText("Cancelar")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)

    def changes(self):
        return [
            (field, value)
            for field, read in self.items
            if (value := read()) != field.value and (field.kind != RADIO or value)
        ]


def fill_fields(page, env, changes):
    for f, value in changes:
        with annotation(page, f.index) as a:
            if not raw.FORM_SetFocusedAnnot(env, a):
                raise ValueError(f"No se pudo activar el campo {f.label}.")
            try:
                if f.kind in (CHECKBOX, RADIO):
                    if bool(raw.FPDFAnnot_IsChecked(env, a)) != value:
                        l, b, r, t = f.rect
                        raw.FORM_OnLButtonDown(env, page, 0, (l + r) / 2, (b + t) / 2)
                        raw.FORM_OnLButtonUp(env, page, 0, (l + r) / 2, (b + t) / 2)
                elif isinstance(value, tuple):
                    for j in range(len(f.options)):
                        if bool(raw.FPDFAnnot_IsOptionSelected(env, a, j)) != (
                            j in value
                        ):
                            raw.FORM_SetIndexSelected(env, page, j, j in value)
                else:
                    raw.FORM_SelectAllText(env, page)
                    raw.FORM_ReplaceSelection(
                        env, page, wide(value.replace("\r\n", "\n").replace("\n", "\r"))
                    )
            finally:
                raw.FORM_ForceToKillFocus(env)
    actual = {field.index: field.value for field in fields(page, env)}
    for field, expected in changes:
        stored = actual.get(field.index)
        if isinstance(expected, str) and isinstance(stored, str):
            stored = stored.replace("\r\n", "\n").replace("\r", "\n")
            expected = expected.replace("\r\n", "\n").replace("\r", "\n")
        if stored != expected:
            raise ValueError(
                f"El formulario no aceptó el valor de «{field.label}». Revisa las opciones y los límites del campo."
            )
