"""Page script for the translation layers of an HT project."""

from PySide6.QtCore import QSignalBlocker, QRectF, Qt
from PySide6.QtGui import QColor, QPen, QUndoCommand
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


def reading_order(layers, direction):
    """Group boxes sharing a horizontal band, then traverse each row."""
    boxes = [
        (i, QRectF(*layer["rect"]))
        for i, layer in enumerate(layers)
        if layer["kind"] == "text"
    ]
    boxes.sort(key=lambda pair: pair[1].top())
    order, row = [], []

    def finish_row():
        row.sort(key=lambda pair: pair[1].center().x(), reverse=direction == "rtl")
        order.extend(i for i, _ in row)
        row.clear()

    for i, rect in boxes:
        if row:
            overlap = min(bottom, rect.bottom()) - rect.top()
            if overlap < 0.45 * min(bottom - top, rect.height()):
                finish_row()
        if row:
            top, bottom = rect.top(), min(bottom, rect.bottom())
        else:
            top, bottom = rect.top(), rect.bottom()
        row.append((i, rect))
    finish_row()
    # Stable sort leaves unranked (new) boxes in reading order after the manual list.
    return sorted(order, key=lambda i: layers[i].get("script_rank", float("inf")))


class ScriptChange(QUndoCommand):
    def __init__(self, title, apply, before, after):
        super().__init__(title)
        self.apply, self.before, self.after = apply, before, after

    def undo(self):
        self.apply(self.before)

    def redo(self):
        self.apply(self.after)


def draw_numbers(painter, boxes, active):
    if not boxes:
        return
    painter.save()
    transform = painter.worldTransform()
    painter.resetTransform()
    for n, (key, rect) in enumerate(boxes, 1):
        box = transform.mapRect(rect)
        color = QColor("#ffeeb3") if key == active else QColor("#74e7cc")
        if key == active:
            painter.setPen(QPen(color, 2))
            painter.setBrush(QColor(26, 92, 86, 35))
            painter.drawRect(box)
        label = str(n)
        badge = QRectF(
            box.topLeft().x(),
            box.topLeft().y(),
            max(20, painter.fontMetrics().horizontalAdvance(label) + 8),
            20,
        )
        painter.setPen(QPen(color, 1))
        painter.setBrush(QColor("#16242b"))
        painter.drawRoundedRect(badge, 4, 4)
        painter.drawText(badge, Qt.AlignCenter, label)
    painter.restore()


class ScriptPanel(QWidget):
    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.page = None
        self.keys = []
        self.setMinimumWidth(175)
        self.setMaximumWidth(275)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 0, 0, 0)
        self.heading = QLabel()
        self.heading.setObjectName("section")
        layout.addWidget(self.heading)
        self.direction = QComboBox()
        self.direction.addItem("Izquierda a derecha", "ltr")
        self.direction.addItem("Derecha a izquierda · Manga", "rtl")
        self.direction.setAccessibleName("Orden de lectura del proyecto")
        layout.addWidget(self.direction)
        self.rows = QListWidget()
        self.rows.setWordWrap(True)
        self.rows.setAccessibleName("Guion de traducción de la página")
        layout.addWidget(self.rows, 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        self.up = QPushButton("↑")
        self.down = QPushButton("↓")
        for button, step, label in (
            (self.up, -1, "Adelantar globo"),
            (self.down, 1, "Retrasar globo"),
        ):
            button.setToolTip(label)
            button.setAccessibleName(label)
            button.clicked.connect(lambda checked=False, delta=step: self.move(delta))
            bar.addWidget(button)
        self.auto = QPushButton("Automático")
        self.auto.setToolTip("Restablecer el orden por posición en esta página")
        self.auto.clicked.connect(self.reset_order)
        bar.addWidget(self.auto)
        self.direction.currentIndexChanged.connect(self.change_direction)
        self.rows.currentItemChanged.connect(self.selection)
        self.rows.itemClicked.connect(self.jump)
        self.rows.itemActivated.connect(self.jump)
        self.rows.itemChanged.connect(self.mark)

    def refresh(self):
        e = self.editor
        layers = e.layers.get(e.index, [])
        order = reading_order(layers, e.script_direction)
        old = self.rows.currentItem()
        selected = (
            old.data(Qt.UserRole) if old is not None and self.page == e.index else None
        )
        self.page = e.index
        self.heading.setText(f"Guion · Página {e.index+1}")
        with QSignalBlocker(self.direction):
            self.direction.setCurrentIndex(self.direction.findData(e.script_direction))
        with QSignalBlocker(self.rows):
            if order != self.keys:
                self.rows.clear()
                for key in order:
                    item = QListWidgetItem(self.rows)
                    item.setData(Qt.UserRole, key)
                    item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                self.keys = order
            for row, key in enumerate(order):
                layer = layers[key]
                item = self.rows.item(row)
                item.setText(f"{row+1}.  {layer['text']}")
                item.setCheckState(
                    Qt.Checked if layer.get("reviewed") else Qt.Unchecked
                )
                item.setToolTip(
                    "Revisado" if layer.get("reviewed") else "Pendiente de revisión"
                )
            self.rows.setCurrentRow(order.index(selected) if selected in order else -1)
        reviewed = sum(bool(layers[i].get("reviewed")) for i in order)
        manual = any("script_rank" in layers[i] for i in order)
        summary = f"{reviewed} de {len(order)} revisados"
        if manual:
            summary += " · Orden manual"
        self.status.setText(
            summary if order else "Rotula un globo para añadirlo al guion."
        )
        self.auto.setEnabled(manual)
        e.canvas.script_boxes = [(i, QRectF(*layers[i]["rect"])) for i in order]
        self.selection()

    def selection(self, *_):
        row = self.rows.currentRow()
        self.up.setEnabled(row > 0)
        self.down.setEnabled(0 <= row < self.rows.count() - 1)
        self.editor.canvas.script_active = (
            self.keys[row] if 0 <= row < len(self.keys) else None
        )
        self.editor.canvas.viewport().update()

    def jump(self, item):
        canvas = self.editor.canvas
        key = item.data(Qt.UserRole)
        rect = QRectF(*self.editor.layers[self.editor.index][key]["rect"])
        canvas.zoom = 1
        canvas.scale_page()
        extent = canvas.transform().mapRect(rect)
        canvas.zoom = max(
            1,
            min(
                12,
                0.68 * canvas.viewport().width() / max(1, extent.width()),
                0.68 * canvas.viewport().height() / max(1, extent.height()),
            ),
        )
        canvas.scale_page()
        canvas.centerOn(rect.center())
        self.selection()

    def record(self, title, field, values):
        editor, page = self.editor, self.editor.index
        layers = editor.layers[page]
        previous = {i: layers[i].get(field) for i in values}
        if values == previous:
            return

        def apply(state):
            for i, value in state.items():
                layer = dict(editor.layers[page][i])
                if value is None:
                    layer.pop(field, None)
                else:
                    layer[field] = value
                editor.layers[page][i] = layer
            if editor.index != page:
                editor.show_page(page)
            else:
                editor.refresh_script()

        editor.history.push(ScriptChange(title, apply, previous, values))

    def mark(self, item):
        self.record(
            "Revisar globo",
            "reviewed",
            {item.data(Qt.UserRole): True if item.checkState() == Qt.Checked else None},
        )

    def move(self, delta):
        row = self.rows.currentRow()
        dest = row + delta
        if row < 0 or not 0 <= dest < len(self.keys):
            return
        order = self.keys.copy()
        order.insert(dest, order.pop(row))
        self.record(
            "Reordenar guion", "script_rank", {i: n for n, i in enumerate(order)}
        )

    def reset_order(self):
        self.record("Orden automático", "script_rank", {i: None for i in self.keys})

    def change_direction(self):
        editor = self.editor

        def apply(value):
            editor.script_direction = value
            editor.refresh_script()

        editor.history.push(
            ScriptChange(
                "Sentido de lectura",
                apply,
                editor.script_direction,
                self.direction.currentData(),
            )
        )
