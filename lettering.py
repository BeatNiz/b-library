"""Non-destructive lettering projects and full-book comic export."""

import json
import os
import re
import shutil
import zipfile
from contextlib import closing
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile

from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QPointF, QRectF, QSaveFile, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath, QPen, QTextLayout, QTextOption, QTextCharFormat

from books import MAX_ENTRY
from catalog import FORMATS
from conversion import ConversionCancelled, write_rar_pages


def page_image(book, index):
    image = book.editing_page(index).convert("RGB")
    return QImage(
        image.tobytes(), image.width, image.height, image.width * 3, QImage.Format_RGB888
    ).copy()


def stroke_path(points):
    path = QPainterPath(QPointF(*points[0]))
    for point in points[1:]:
        path.lineTo(QPointF(*point))
    return path


DIALOGUE_FLAGS = Qt.AlignCenter | Qt.TextWordWrap


STYLE_NAMES = {"dialogue": "Diálogo", "narrator": "Narrador", "shout": "Grito"}


def project_styles():
    base = dict(
        font="Comic Neue",
        size=36,
        color="#16151b",
        align="center",
        spacing=100,
        outline=0,
        outline_color="#ffffff",
    )
    return {
        "dialogue": dict(base),
        "narrator": dict(base, font="Georgia", size=30, align="left"),
        "shout": dict(base, font="Bangers", size=48, outline=1),
    }


def valid_style(style):
    def rgb(value):
        return isinstance(value, str) and re.fullmatch("#[0-9A-Fa-f]{6}", value)

    return (
        isinstance(style, dict)
        and set(style) == set(project_styles()["dialogue"])
        and isinstance(style["font"], str)
        and bool(style["font"].strip())
        and rgb(style["color"])
        and rgb(style["outline_color"])
        and style["align"] in ("left", "center", "right")
        and type(style["size"]) is int
        and 1 <= style["size"] <= 512
        and type(style["spacing"]) is int
        and 60 <= style["spacing"] <= 200
        and type(style["outline"]) is int
        and 0 <= style["outline"] <= 12
    )


def styled_lines(layer, size):
    """Shape text once per layout, using the same line positions for measuring and painting."""
    font = QFont(layer["font"])
    font.setPixelSize(size)
    pad = layer["outline"] / 2
    width = max(0, layer["rect"][2] - 2 * pad)
    layouts = []
    y = bottom = widest = 0
    for paragraph in layer["text"].split("\n"):
        layout = QTextLayout(paragraph, font)
        option = QTextOption()
        option.setWrapMode(QTextOption.WordWrap)
        layout.setTextOption(option)
        if paragraph and layer["outline"]:
            fmt = QTextCharFormat()
            pen = QPen(QColor(layer["outline_color"]), layer["outline"])
            pen.setJoinStyle(Qt.RoundJoin)
            fmt.setTextOutline(pen)
            fmt.setForeground(QColor(layer["color"]))
            span = QTextLayout.FormatRange()
            span.start, span.length, span.format = (
                0,
                len(paragraph.encode("utf-16-le")) // 2,
                fmt,
            )
            layout.setFormats([span])
        layout.beginLayout()
        while (line := layout.createLine()).isValid():
            line.setLineWidth(width)
            natural = line.naturalTextWidth()
            remaining = width - natural
            x = {"left": 0, "center": remaining / 2, "right": remaining}[layer["align"]]
            line.setPosition(QPointF(pad + x, y))
            widest = max(widest, natural)
            bottom = max(bottom, y + line.height())
            y += line.height() * layer["spacing"] / 100
        layout.endLayout()
        layouts.append(layout)
    return layouts, widest + 2 * pad, bottom + 2 * pad


def dialogue_fit(layer):
    """Return the rendered pixel size and whether any text would be clipped."""
    area = QRectF(*layer["rect"])
    font = QFont(layer["font"])

    def fits(size):
        if "align" in layer:
            _, width, height = styled_lines(layer, size)
            return width <= area.width() and height <= area.height()
        font.setPixelSize(size)
        bounds = QFontMetricsF(font).boundingRect(area, DIALOGUE_FLAGS, layer["text"])
        return bounds.width() <= area.width() and bounds.height() <= area.height()

    requested = layer["size"]
    if fits(requested):
        return requested, False
    if not layer.get("auto_fit", True):
        return requested, True
    low, high = 1, requested
    while low < high:
        mid = (low + high + 1) // 2
        if fits(mid):
            low = mid
        else:
            high = mid - 1
    return low, not fits(low)


def draw_layer(painter, layer, fit=None):
    color = QColor(layer["color"])
    kind = layer["kind"]
    if kind == "brush":
        painter.setPen(QPen(color, layer["width"], Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(Qt.NoBrush)
        if len(layer["points"]) == 1:
            painter.drawPoint(QPointF(*layer["points"][0]))
        else:
            painter.drawPath(stroke_path(layer["points"]))
        return
    rect = QRectF(*layer["rect"])
    if kind == "mask":
        painter.fillRect(rect, color)
        return
    painter.setPen(color)
    font = QFont(layer["font"])
    size, _ = fit if fit is not None else dialogue_fit(layer)
    font.setPixelSize(size)
    painter.setFont(font)
    painter.save()
    painter.setClipRect(rect, Qt.IntersectClip)
    if "align" in layer:
        layouts, _, height = styled_lines(layer, size)
        origin = QPointF(rect.x(), rect.y()+(rect.height()-height+layer["outline"])/2)
        for layout in layouts:
            layout.draw(painter, origin)
    else:
        painter.drawText(rect, DIALOGUE_FLAGS, layer["text"])
    painter.restore()


def composite(base, layers):
    if not layers:
        return base
    image = base.convertToFormat(QImage.Format_RGB32)
    painter = QPainter(image)
    try:
        painter.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        for layer in layers:
            draw_layer(painter, layer)
    finally:
        painter.end()
    return image


def write_project(target, book, index, layers, styles=None, *, direction="ltr"):
    target = Path(target)
    if target.suffix.lower() != ".bht":
        raise ValueError("El proyecto debe tener la extensión .bht.")
    try:
        source = os.path.relpath(book.path, target.resolve().parent)
    except ValueError:  # Different Windows volumes.
        source = str(book.path)
    if styles is None:
        styles = project_styles()
        for items in layers.values():
            for layer in items:
                key = layer.get("style")
                if key in styles:
                    styles[key] = {field: layer[field] for field in styles[key]}
    data = json.dumps(
        {"version": 3, "direction": direction, "source": source, "pages": book.count, "page": index, "layers": layers,
         "styles": styles},
        ensure_ascii=False,
    ).encode("utf8")
    output = QSaveFile(str(target))
    if (
        not output.open(QIODevice.WriteOnly)
        or output.write(data) != len(data)
        or not output.commit()
    ):
        raise OSError(output.errorString())


def valid_layer(layer):
    def coords(values, n):
        return (
            isinstance(values, list)
            and len(values) == n
            and all(type(v) in (int, float) and 0 <= v <= 16000 for v in values)
        )

    if not isinstance(layer, dict) or not re.fullmatch("#[0-9a-fA-F]{6}", str(layer.get("color"))):
        return False
    if layer.get("kind") == "brush":
        points = layer.get("points")
        return (
            type(layer.get("width")) is int
            and 1 <= layer["width"] <= 512
            and isinstance(points, list)
            and bool(points)
            and all(coords(p, 2) for p in points)
        )
    rect = layer.get("rect")
    if not coords(rect, 4) or min(rect[2:]) <= 0:
        return False
    return layer.get("kind") == "mask" or (
        layer.get("kind") == "text"
        and isinstance(layer.get("text"), str)
        and isinstance(layer.get("font"), str)
        and bool(layer["font"])
        and type(layer.get("reviewed", False)) is bool
        and type(layer.get("script_rank", 0)) is int and layer.get("script_rank", 0) >= 0
        and type(layer.get("auto_fit", True)) is bool
        and type(layer.get("size")) is int
        and 1 <= layer["size"] <= 512
    )


def read_project(target, *, with_styles=False, with_script=False):
    target = Path(target)
    data = json.loads(target.read_text("utf8"))
    if (
        not isinstance(data, dict)
        or data.get("version") not in (1, 2, 3)
        or not isinstance(data.get("source"), str)
    ):
        raise ValueError("Proyecto HT incompatible.")
    source = (target.parent / data["source"]).resolve()
    count, index = data.get("pages"), data.get("page")
    if (
        source.suffix.lower() not in FORMATS
        or type(count) is not int
        or type(index) is not int
        or not 0 <= index < count
        or not isinstance(data.get("layers"), dict)
    ):
        raise ValueError("El proyecto no tiene una fuente o página válida.")
    styles = data.get("styles") if data["version"] >= 2 else project_styles()
    if not isinstance(styles, dict) or set(styles) != set(STYLE_NAMES) or not all(valid_style(v) for v in styles.values()):
        raise ValueError("Los estilos del proyecto son inválidos.")
    direction = data.get("direction") if data["version"] >= 3 else None
    if data["version"] >= 3 and direction not in ("ltr", "rtl"):
        raise ValueError("El sentido de lectura del guion es inválido.")
    layers = {}
    for key, items in data["layers"].items():
        if (
            not key.isascii()
            or not key.isdecimal()
            or not 0 <= int(key) < count
            or not isinstance(items, list)
            or not all(valid_layer(item) for item in items)
        ):
            raise ValueError("El proyecto contiene una edición inválida.")
        for layer in items:
            if "style" in layer:
                if layer["kind"] != "text" or not isinstance(layer["style"],str) or layer["style"] not in styles:
                    raise ValueError("El globo hace referencia a un estilo desconocido.")
                layer.update(styles[layer["style"]])
            elif layer["kind"] == "text" and "align" in layer:
                style = {k: layer.get(k) for k in styles["dialogue"]}
                if not valid_style(style):
                    raise ValueError("El formato del globo es inválido.")
        layers[int(key)] = items
    result = source, count, index, layers
    if with_script:
        return *result, styles, direction
    return (*result, styles) if with_styles else result


def comic_pages(book, layers, progress):
    for i in range(book.count):
        if not progress(i):
            raise ConversionCancelled
        name = f"{i+1:06d}"
        if not book.pdf and not book.ebook and not layers.get(i):
            entry = book.entries[i]
            if entry.file_size > MAX_ENTRY:
                raise ValueError(f"La página {i+1} supera el límite de 128 MB.")
            with book.source.open(entry) as stream:
                yield name + Path(entry.filename).suffix, stream
        else:
            result = composite(page_image(book, i), layers.get(i, []))
            data = QByteArray()
            buffer = QBuffer(data)
            buffer.open(QIODevice.WriteOnly)
            if not result.save(buffer, "PNG"):
                raise OSError("No se pudo escribir la página traducida.")
            yield name + ".png", BytesIO(bytes(data))


def export_comic(target, book, layers, progress):
    target = Path(target)
    suffix = target.suffix.lower()
    if suffix not in {".cbr", ".cbz"}:
        raise ValueError("Elige un destino con extensión .cbr o .cbz.")
    if target.resolve() == book.path or (target.exists() and target.samefile(book.path)):
        raise ValueError("Elige un nombre distinto al del cómic original.")
    with NamedTemporaryFile(dir=target.parent, delete=False) as temp:
        staged = Path(temp.name)
    try:
        with closing(comic_pages(book, layers, progress)) as pages:
            if suffix == ".cbz":
                with zipfile.ZipFile(staged, "w", allowZip64=True) as archive:
                    for name, stream in pages:
                        with archive.open(name, "w", force_zip64=True) as output:
                            shutil.copyfileobj(stream, output)
            else:
                write_rar_pages(staged, ((name, stream.read()) for name, stream in pages))
        if not progress(book.count):
            return False
        os.replace(staged, target)
        return True
    except ConversionCancelled:
        return False
    finally:
        staged.unlink(missing_ok=True)
