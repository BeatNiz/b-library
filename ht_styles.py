"""Project-scoped lettering style editor and undo command."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter, QUndoCommand
from PySide6.QtWidgets import (
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QPushButton,
    QSpinBox,
    QWidget,
)

from lettering import STYLE_NAMES, draw_layer


class StyleChange(QUndoCommand):
    def __init__(self, editor, key, new):
        super().__init__("Editar estilo " + STYLE_NAMES[key])
        self.editor = editor
        self.key = key
        self.old = editor.styles[key]
        self.new = new

    def apply(self, definition):
        self.editor.styles[self.key] = definition
        for layers in self.editor.layers.values():
            for index, layer in enumerate(layers):
                if layer.get("style") == self.key:
                    layers[index] = {**layer, **definition}
        self.editor.show_page(self.editor.index)

    def redo(self):
        self.apply(self.new)

    def undo(self):
        self.apply(self.old)


class StyleSample(QWidget):
    def __init__(self, dialog, label):
        super().__init__(dialog)
        self.dialog = dialog
        self.label = label
        self.setMinimumSize(280, 95)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        painter.fillRect(self.rect(), Qt.white)
        draw_layer(
            painter,
            dict(
                self.dialog.definition(),
                kind="text",
                rect=[8, 6, self.width() - 16, self.height() - 12],
                text=self.label + "\nAsí se verá la traducción.",
            ),
        )
        painter.end()


class StyleDialog(QDialog):
    def __init__(self, editor, key):
        super().__init__(editor)
        style = editor.styles[key]
        self.setWindowTitle(f"Estilo del proyecto · {STYLE_NAMES[key]}")
        form = QFormLayout(self)
        self.family = QComboBox()
        self.family.addItems(
            list(dict.fromkeys([*editor.fonts, style["font"], *editor.system_fonts]))
        )
        self.family.setCurrentText(style["font"])
        form.addRow("Fuente", self.family)

        def spin(label, low, high, suffix, value):
            widget = QSpinBox()
            widget.setRange(low, high)
            widget.setSuffix(suffix)
            widget.setValue(value)
            form.addRow(label, widget)
            return widget

        self.size = spin("Tamaño de letra", 1, 512, " px", style["size"])
        self.spacing = spin("Interlineado", 60, 200, " %", style["spacing"])
        self.align = QComboBox()
        for label, value in (
            ("Izquierda", "left"),
            ("Centro", "center"),
            ("Derecha", "right"),
        ):
            self.align.addItem(label, value)
        self.align.setCurrentIndex(self.align.findData(style["align"]))
        form.addRow("Alineación", self.align)
        self.outline = spin("Grosor del contorno", 0, 12, " px", style["outline"])
        self.colors = {}
        for field, label in (
            ("color", "Tinta"),
            ("outline_color", "Color del contorno"),
        ):
            button = QPushButton()
            self.colors[field] = button
            self.set_color(field, style[field])
            button.clicked.connect(lambda checked=False, k=field: self.pick(k))
            form.addRow(label, button)
        self.preview = StyleSample(self, STYLE_NAMES[key])
        form.addRow(self.preview)
        for signal in (
            self.size.valueChanged,
            self.spacing.valueChanged,
            self.outline.valueChanged,
            self.family.currentIndexChanged,
            self.align.currentIndexChanged,
        ):
            signal.connect(self.preview.update)
        buttons = QDialogButtonBox(QDialogButtonBox.Apply | QDialogButtonBox.Cancel)
        apply = buttons.button(QDialogButtonBox.Apply)
        apply.setText("Aplicar al proyecto")
        apply.clicked.connect(self.accept)
        buttons.button(QDialogButtonBox.Cancel).setText("Cancelar")
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def set_color(self, key, color):
        button = self.colors[key]
        button.setText(color.upper())
        button.setStyleSheet(f"border-left:12px solid {color};")

    def pick(self, key):
        color = QColorDialog.getColor(QColor(self.colors[key].text()), self)
        if color.isValid():
            self.set_color(key, color.name())
            self.preview.update()

    def definition(self):
        return dict(
            font=self.family.currentText(),
            size=self.size.value(),
            color=self.colors["color"].text().lower(),
            align=self.align.currentData(),
            spacing=self.spacing.value(),
            outline=self.outline.value(),
            outline_color=self.colors["outline_color"].text().lower(),
        )
