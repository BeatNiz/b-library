"""Offline OCR in an isolated process. The editor owns the original document."""
import asyncio
import ctypes as ct
import json
from contextlib import closing
from pathlib import Path
import sys

import pypdfium2 as pdfium
import pypdfium2.raw as raw


def languages():
    from winrt.windows.media.ocr import OcrEngine
    return [(lang.display_name, lang.language_tag) for lang in OcrEngine.available_recognizer_languages]


async def recognize(page, engine, limit):
    from winrt.windows.graphics.imaging import SoftwareBitmap, BitmapPixelFormat
    from winrt.windows.storage.streams import DataWriter
    width, height = page.get_size()
    scale = min(3, (min(limit, 3000) - 1) / max(width, height))
    with closing(page.render(scale=scale, grayscale=True, draw_annots=False)) as bitmap:
        image = bitmap.to_pil().convert("L")
        mapping = bitmap.get_posconv(page)
        with DataWriter() as writer, SoftwareBitmap(BitmapPixelFormat.GRAY8, *image.size) as software:
            writer.write_bytes(image.tobytes())
            software.copy_from_buffer(writer.detach_buffer())
            result = await engine.recognize_async(software)
        words = []
        for line in result.lines:
            for word in line.words:
                r = word.bounding_rect
                if not word.text.strip() or min(r.width, r.height) <= 0:
                    continue
                # Baseline start, baseline end and top-left in PDF coordinates.
                points = [mapping.to_page(round(x), round(y)) for x, y in (
                    (r.x, r.y+r.height), (r.x+r.width, r.y+r.height), (r.x, r.y))]
                words.append((word.text, points))
        return words


def make_font(doc, chars):
    # A searchable invisible CID font maps each OCR character to Unicode,
    # independently of whether a visual font for that language is installed.
    codes = {char: i for i, char in enumerate(sorted(chars), 1)}
    if len(codes) >= 65535:
        raise ValueError("El OCR excede el repertorio de caracteres por documento.")
    lines = ["/CIDInit /ProcSet findresource begin 12 dict begin begincmap",
             "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
             "/CMapName /BLibraryOCR def /CMapType 2 def",
             "1 begincodespacerange <0000> <FFFF> endcodespacerange"]
    entries = [f"<{code:04X}> <{char.encode('utf-16-be').hex()}>" for char, code in codes.items()]
    for i in range(0, len(entries), 100):
        chunk = entries[i:i+100]
        lines.extend([f"{len(chunk)} beginbfchar", *chunk, "endbfchar"])
    lines.append("endcmap CMapName currentdict /CMap defineresource pop end end")
    data = (Path(__file__).parent / "assets/fonts/comicneue/ComicNeue-Regular.ttf").read_bytes()
    glyphs = bytes(2) + bytes([0, 36]) * len(codes)
    def buffer(value):
        return (ct.c_uint8 * len(value)).from_buffer_copy(value)
    font = raw.FPDFText_LoadCidType2Font(doc, buffer(data), len(data), "\n".join(lines).encode(),
                                         buffer(glyphs), len(glyphs))
    if not font:
        raise ValueError("No se pudo crear la fuente de reconocimiento.")
    return font, codes


def insert_words(doc, page, font, codes, words):
    for text, (origin, right, top) in words:
        obj = raw.FPDFPageObj_CreateTextObj(doc, font, 1)
        if not obj:
            raise ValueError("No se pudo crear la capa de texto.")
        try:
            encoded = (ct.c_uint32 * len(text))(*(codes[c] for c in text))
            if not raw.FPDFText_SetCharcodes(obj, encoded, len(text)):
                raise ValueError("No se pudo codificar el texto reconocido.")
            left, bottom, xmax, ymax = [ct.c_float() for _ in range(4)]
            if not raw.FPDFPageObj_GetBounds(obj, left, bottom, xmax, ymax):
                raise ValueError("No se pudo medir el texto reconocido.")
            w, h = max(.01, xmax.value-left.value), max(.01, ymax.value-bottom.value)
            a, b = ((right[i]-origin[i])/w for i in (0, 1))
            c, d = ((top[i]-origin[i])/h for i in (0, 1))
            matrix = raw.FS_MATRIX(a, b, c, d, origin[0]-a*left.value-c*bottom.value,
                                    origin[1]-b*left.value-d*bottom.value)
            if not (raw.FPDFPageObj_SetMatrix(obj, matrix)
                    and raw.FPDFTextObj_SetTextRenderMode(obj, raw.FPDF_TEXTRENDERMODE_INVISIBLE)
                    and raw.FPDFPage_InsertObject(page, obj)):
                raise ValueError("No se pudo insertar el texto invisible.")
        except Exception:
            raw.FPDFPageObj_Destroy(obj)
            raise
    if not raw.FPDFPage_GenerateContent(page):
        raise ValueError("No se pudo guardar la capa OCR.")


async def process(request, report):
    from winrt.windows.globalization import Language
    from winrt.windows.media.ocr import OcrEngine
    engine = OcrEngine.try_create_from_language(Language(request["language"]))
    if engine is None:
        raise ValueError("Instala el reconocimiento de texto para este idioma en Windows.")
    folder = Path(request["folder"])
    pages = request["pages"]
    changed = skipped = empty = 0
    chars = set()
    with closing(pdfium.PdfDocument(folder/"source.pdf", password=request.get("password"))) as doc:
        with (folder/"words.jsonl").open("w+", encoding="utf8") as results:
            for i, index in enumerate(pages):
                report({"progress": i, "page": index+1})
                with closing(doc[index]) as page:
                    with closing(page.get_textpage()) as layer:
                        if layer.get_text_bounded().strip():
                            skipped += 1
                            continue
                    words = await recognize(page, engine, OcrEngine.max_image_dimension)
                if words:
                    changed += 1
                    for word, _ in words:
                        chars.update(word)
                    results.write(json.dumps([index, words])+"\n")
                else:
                    empty += 1
            if changed:
                results.seek(0)
                font, codes = make_font(doc, chars)
                try:
                    for line in results:
                        index, words = json.loads(line)
                        report({"progress": len(pages), "page": index+1})
                        with closing(doc[index]) as page:
                            insert_words(doc, page, font, codes, words)
                    doc.save(folder/"result.pdf")
                finally:
                    raw.FPDFFont_Close(font)
    report({"changed": changed, "skipped": skipped, "empty": empty})


def main():
    from cover_worker import binary_stream
    source = binary_stream(sys.stdin, -10, "rb")
    output = binary_stream(sys.stdout, -11, "wb")
    def report(event):
        output.write(json.dumps(event).encode("ascii")+b"\n")
        output.flush()
    try:
        asyncio.run(process(json.loads(source.readline()), report))
        return 0
    except Exception as exc:
        report({"error": str(exc) or type(exc).__name__})
        return 1


if __name__ == "__main__":
    sys.exit(main())
