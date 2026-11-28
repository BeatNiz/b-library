"""PDFium operations used by PE. Coordinates are PDF page units (left, bottom, right, top)."""

import ctypes as ct
import math
import os
import re
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile

import pypdfium2 as pdfium
import pypdfium2.raw as raw
from PySide6.QtGui import QImage


def render_page(page, scale):
    w, h = page.get_size()
    if min(w, h) <= 0:
        raise ValueError("La página tiene dimensiones inválidas.")
    scale = min(scale, math.sqrt(10_000_000 / (w * h)), 16000 / max(w, h))
    with closing(page.render(scale=max(scale, 1 / max(w, h)), draw_annots=True)) as bitmap:
        pixels = bitmap.to_pil().convert("RGB")
        image = QImage(
            pixels.tobytes(), pixels.width, pixels.height, pixels.width * 3, QImage.Format_RGB888
        ).copy()
        return image, bitmap.get_posconv(page)


def find_on_page(page, query):
    matches = []
    with closing(page.get_textpage()) as text, closing(text.search(query)) as search:
        while occurrence := search.get_next():
            count = text.count_rects(*occurrence)
            boxes = [text.get_rect(i) for i in range(count)]
            if boxes:
                matches.append(boxes)
    return matches


def add_annotation(page, bounds, note=None):
    kind = raw.FPDF_ANNOT_HIGHLIGHT if note is None else raw.FPDF_ANNOT_TEXT
    index = raw.FPDFPage_GetAnnotCount(page)
    annot = raw.FPDFPage_CreateAnnot(page, kind)
    if not annot:
        raise ValueError("No se pudo crear la anotación.")
    left, bottom, right, top = bounds
    try:
        ok = raw.FPDFAnnot_SetRect(annot, raw.FS_RECTF(left, top, right, bottom))
        if note is None:
            quad = raw.FS_QUADPOINTSF(left, top, right, top, left, bottom, right, bottom)
            ok = ok and raw.FPDFAnnot_AppendAttachmentPoints(annot, quad)
            ok = ok and raw.FPDFAnnot_SetColor(annot, 0, 255, 218, 57, 125)
        else:
            encoded = ct.create_string_buffer((note + "\0").encode("utf-16-le"))
            ok = ok and raw.FPDFAnnot_SetStringValue(
                annot, b"Contents", ct.cast(encoded, raw.FPDF_WIDESTRING)
            )
            ok = ok and raw.FPDFAnnot_SetColor(annot, 0, 255, 185, 58, 255)
        if not ok or not raw.FPDFAnnot_SetFlags(annot, raw.FPDF_ANNOT_FLAG_PRINT):
            raise ValueError("No se pudo guardar la anotación en la página.")
    except Exception:
        raw.FPDFPage_CloseAnnot(annot)
        raw.FPDFPage_RemoveAnnot(page, index)
        raise
    raw.FPDFPage_CloseAnnot(annot)


def annotations(page):
    rows = []
    for index in range(raw.FPDFPage_GetAnnotCount(page)):
        annot = raw.FPDFPage_GetAnnot(page, index)
        if not annot:
            continue
        try:
            kind = raw.FPDFAnnot_GetSubtype(annot)
            if kind not in (raw.FPDF_ANNOT_TEXT, raw.FPDF_ANNOT_HIGHLIGHT):
                continue
            length = raw.FPDFAnnot_GetStringValue(annot, b"Contents", None, 0)
            buf = (raw.FPDF_WCHAR * (length // 2))()
            raw.FPDFAnnot_GetStringValue(annot, b"Contents", buf, length)
            note = bytes(buf).decode("utf-16-le", errors="replace").rstrip("\0")
            rows.append((index, note or ("Nota" if kind == raw.FPDF_ANNOT_TEXT else "Resaltado")))
        finally:
            raw.FPDFPage_CloseAnnot(annot)
    return rows


def move_page(doc, source, dest):
    if not 0 <= source < len(doc) or not 0 <= dest < len(doc):
        raise ValueError("Página fuera de rango.")
    if not raw.FPDF_MovePages(doc, (ct.c_int * 1)(source), 1, dest):
        raise ValueError("No se pudo mover la página.")


def page_range(text, count):
    """Turn a numbered selection into unique, ordered zero-based pages."""
    pages = {}
    for block in text.split(","):
        match = re.fullmatch(r"\s*([0-9]+)(?:\s*-\s*([0-9]+))?\s*", block)
        if not match:
            raise ValueError("Indica páginas o intervalos separados por comas, por ejemplo 1,3-5.")
        first = int(match[1])
        last = int(match[2] or match[1])
        if not 1 <= first <= last <= count:
            raise ValueError(f"El rango debe estar entre 1 y {count}.")
        pages.update(dict.fromkeys(range(first - 1, last)))
    return list(pages)


def save_copy(doc, original, destination, password=None):
    destination = Path(destination)
    if destination.suffix.lower() != ".pdf":
        raise ValueError("Elige un archivo con extensión .pdf.")
    if destination.resolve() == original or (
        destination.exists() and destination.samefile(original)
    ):
        raise ValueError("Elige otro nombre para la copia del PDF.")
    with NamedTemporaryFile(dir=destination.parent, suffix=".pdf", delete=False) as tmp:
        staged = Path(tmp.name)
    try:
        doc.save(staged)
        with closing(pdfium.PdfDocument(staged, password=password)) as check:
            if len(check) != len(doc):
                raise ValueError("La copia quedó incompleta.")
        os.replace(staged, destination)
    finally:
        staged.unlink(missing_ok=True)
