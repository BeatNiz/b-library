"""Ordered image collections and portable CBZ, stored RAR5 and PDF export."""

import os
import re
import struct
import tempfile
from io import BytesIO

import zipfile
import zlib
from pathlib import Path

from PIL import Image, ImageOps
from PySide6.QtCore import QFile, QFileDevice, QIODevice, QMarginsF, QRect, QSizeF
from PySide6.QtGui import QImage, QPageLayout, QPageSize, QPainter, QPdfWriter

from books import IMAGE_TYPES, MAX_ENTRY


INPUT_TYPES = IMAGE_TYPES | {".jfif", ".avif"}


def _order(path):
    return tuple(tuple(int(v) if v.isdecimal() else v for v in re.split(r"(\d+)", part.casefold()))
                 for part in path.parts)


def collect_images(paths, recursive=True):
    result = []
    for path in sorted(map(Path, paths), key=_order):
        if path.is_dir():
            matches = []
            def raise_error(exc):
                raise exc
            for root, dirs, files in os.walk(path, onerror=raise_error):
                dirs[:] = [d for d in dirs if recursive and not (Path(root) / d).is_junction()]
                matches.extend(Path(root) / f for f in files if Path(f).suffix.lower() in INPUT_TYPES)
            result.extend(sorted(matches, key=lambda p: _order(p.relative_to(path))))
        elif path.suffix.lower() in INPUT_TYPES:
            result.append(path)
    return list(dict.fromkeys(p.resolve() for p in result))


def _vint(number):
    data = bytearray()
    while number >= 128:
        data.append(128 | (number & 127))
        number >>= 7
    data.append(number)
    return bytes(data)


def _block(stream, header):
    # RAR 5.0 header CRC includes the variable-length header size.
    encoded = _vint(len(header)) + header
    stream.write(struct.pack("<I", zlib.crc32(encoded)))
    stream.write(encoded)


def _rar_entry(stream, name, data):
    size = _vint(len(data))
    filename = name.encode("utf-8")
    header = (b"\x02\x02" + size + b"\x04" + size + b"\x20" +
              struct.pack("<I", zlib.crc32(data)) + b"\x00\x00" +
              _vint(len(filename)) + filename)
    _block(stream, header)
    stream.write(data)


def write_rar_pages(path, entries):
    with open(path, "wb") as stream:
        stream.write(b"Rar!\x1a\x07\x01\x00")
        _block(stream, b"\x01\x00\x00")
        for name, data in entries:
            _rar_entry(stream, name, data)
        _block(stream, b"\x05\x00\x00")


def _page_image(path, pdf):
    with path.open("rb") as source:
        if os.fstat(source.fileno()).st_size > MAX_ENTRY:
            raise ValueError("La imagen supera los 128 MB.")
        with Image.open(source) as image:
            if image.width * image.height > 80_000_000:
                raise ValueError("La imagen supera los 80 megapíxeles.")
            image.load()
            if pdf:
                oriented = ImageOps.exif_transpose(image)
                rgba = oriented.convert("RGBA")
                page = Image.new("RGB", rgba.size, "white")
                page.paste(rgba, mask=rgba.getchannel("A"))
                return page
            ext = { "JPEG": "jpg", "PNG": "png", "WEBP": "webp", "GIF": "gif",
                    "BMP": "bmp", "TIFF": "tif" }.get(image.format)
            if ext:
                source.seek(0)
                return ext, source.read()
            # Encode formats outside the reader's archive image set as PNG.
            with BytesIO() as buffer:
                ImageOps.exif_transpose(image).convert("RGBA").save(buffer, format="PNG")
                if buffer.tell() > MAX_ENTRY:
                    raise ValueError("La página convertida supera los 128 MB.")
                return "png", buffer.getvalue()


def _pdf_pages(path, pages):
    device = QFile(str(path))
    if not device.open(QIODevice.WriteOnly):
        raise OSError(device.errorString())
    writer = QPdfWriter(device)
    writer.setCreator("B-Library")
    writer.setResolution(72)
    painter = QPainter()
    try:
        for index, image in enumerate(pages):
            size = QPageSize(QSizeF(*image.size), QPageSize.Point, "", QPageSize.ExactMatch)
            if not writer.setPageLayout(QPageLayout(size, QPageLayout.Portrait, QMarginsF(), QPageLayout.Point)):
                raise OSError("No se pudo ajustar el tamaño de la página.")
            if not (writer.newPage() if index else painter.begin(writer)):
                raise OSError("No se pudo escribir la página PDF.")
            painter.setRenderHint(QPainter.LosslessImageRendering)
            pixels = image.tobytes()
            qimage = QImage(pixels, image.width, image.height, 3 * image.width, QImage.Format_RGB888)
            painter.drawImage(QRect(0, 0, writer.width(), writer.height()), qimage)
    finally:
        if painter.isActive():
            painter.end()
        del writer
        ok = device.flush() and device.error() == QFileDevice.NoError
        device.close()
    if not ok:
        raise OSError(device.errorString())


class ConversionCancelled(Exception):
    pass


def convert(paths, target, progress=lambda done: None, cancelled=lambda: False):
    target = Path(target)
    fmt = target.suffix.lower()
    if fmt not in {".cbr", ".cbz", ".pdf"} or not paths:
        raise ValueError("Elige imágenes y un destino CBR, CBZ o PDF.")
    paths = list(map(Path, paths))

    def check_cancel():
        if cancelled():
            raise ConversionCancelled()

    def pages():
        for index, path in enumerate(paths):
            check_cancel()
            try:
                page = _page_image(path, fmt == ".pdf")
            except Exception as exc:
                raise ValueError(f"{path.name} · {exc}") from exc
            yield page
            progress(index + 1)

    fd, tmp = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
    os.close(fd)
    try:
        if fmt == ".pdf":
            _pdf_pages(tmp, pages())
        elif fmt == ".cbz":
            with zipfile.ZipFile(tmp, "w") as archive:
                for i, (ext, data) in enumerate(pages(), 1):
                    archive.writestr(f"{i:06d}.{ext}", data)
        else:
            write_rar_pages(tmp, ((f"{i:06d}.{ext}", data) for i, (ext, data) in enumerate(pages(), 1)))
        check_cancel()
        os.replace(tmp, target)
    finally:
        Path(tmp).unlink(missing_ok=True)
