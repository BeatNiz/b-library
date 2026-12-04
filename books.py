import math
import os
import re
import shutil
import sys
import zipfile
from collections import OrderedDict
from pathlib import Path


IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff"}
EBOOK_TYPES = {".epub", ".fb2", ".txt"}
COMIC_TYPES = {".cbr", ".cbz", ".cbt", ".cb7"}
MAX_ENTRY = 128 * 1024 * 1024


def find_unrar():
    candidates = [
        Path(getattr(sys, "_MEIPASS", ".")) / "UnRAR.exe",
        Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "WinRAR/UnRAR.exe",
    ]
    return next((str(p.resolve()) for p in candidates if p.is_file()), shutil.which("unrar"))


def natural_key(entry):
    return [int(s) if s.isdigit() else s for s in re.split(r"(\d+)", entry.filename.casefold())]


class TarPages:
    def __init__(self, path):
        import tarfile
        self.archive = tarfile.open(path, "r:*")

    def infolist(self):
        from types import SimpleNamespace
        return (SimpleNamespace(filename=e.name, file_size=e.size, member=e)
                for e in self.archive if e.isfile())

    def open(self, entry):
        return self.archive.extractfile(entry.member)

    def close(self):
        self.archive.close()


class SevenZipPages:
    def __init__(self, path):
        from py7zr import SevenZipFile
        self.archive = SevenZipFile(path, max_extract_size=MAX_ENTRY)

    def infolist(self):
        from types import SimpleNamespace
        return (SimpleNamespace(filename=e.filename, file_size=e.uncompressed or 0)
                for e in self.archive.list() if e.is_file)

    def open(self, entry):
        from io import BytesIO
        from py7zr.io import BytesIOFactory
        factory = BytesIOFactory(MAX_ENTRY)
        self.archive.reset()
        self.archive.extract(targets=[entry.filename], factory=factory)
        stream = factory.get(entry.filename)
        stream.seek(0)
        return BytesIO(stream.read())

    def close(self):
        self.archive.close()


class Book:
    def __init__(self, path):
        self.cache = OrderedDict()
        self.cache_bytes = 0
        self.path = Path(path).resolve()
        self.pdf = self.path.suffix.lower() == ".pdf"
        self.ebook = self.path.suffix.lower() in EBOOK_TYPES
        if self.ebook:
            from ebooks import Ebook
            self.source = Ebook(self.path)
        elif self.pdf:
            import pypdfium2 as pdfium

            self.source = pdfium.PdfDocument(self.path)
        elif self.path.suffix.lower() == ".cbz":
            self.source = zipfile.ZipFile(self.path)
        elif self.path.suffix.lower() == ".cb7":
            self.source = SevenZipPages(self.path)
        elif self.path.suffix.lower() == ".cbt":
            self.source = TarPages(self.path)
        elif self.path.suffix.lower() == ".cbr":
            import rarfile

            if tool := find_unrar():
                rarfile.UNRAR_TOOL = tool
            self.source = rarfile.RarFile(self.path)
        else:
            raise ValueError("Formato de lectura no compatible.")
        try:
            if self.ebook:
                self.count = self.source.count
            elif self.pdf:
                self.count = len(self.source)
            else:
                self.entries = sorted(
                    (e for e in self.source.infolist()
                     if Path(e.filename).suffix.lower() in IMAGE_TYPES
                     and "__MACOSX" not in Path(e.filename).parts
                     and not Path(e.filename).name.startswith("._")),
                    key=natural_key,
                )
                self.count = len(self.entries)
            if not self.count:
                raise ValueError("El archivo no contiene páginas compatibles.")
        except Exception:
            self.close()
            raise

    def render(self, index, width, height, fit_width, zoom):
        key = (index, width, height, fit_width, zoom)
        if key in self.cache:
            self.cache.move_to_end(key)
            return self.cache[key]
        image = self._render(index, width, height, fit_width, zoom)
        # Pillow commonly uses four bytes per pixel internally, including RGB.
        size = image.width * image.height * 4
        while self.cache and (self.cache_bytes + size > 64 * 1024**2 or len(self.cache) >= 8):
            _, old = self.cache.popitem(last=False)
            self.cache_bytes -= old.width * old.height * 4
        self.cache[key] = image
        self.cache_bytes += size
        return image

    def thumbnail(self, index):
        # The sidebar retains its visible photos separately from full-size pages.
        return self._render(index, 94, 102, False, 1, jpeg_preview=True)

    def cover(self):
        if self.ebook and self.source.cover_image is not None:
            return self.source.cover_image
        return self._render(0, 240, 300, False, 1, jpeg_preview=True)

    def editing_page(self, index):
        # A fixed working resolution keeps lettering independent of window size and zoom.
        return self._render(index, 0, 0, False, 1, fixed_scale=2 if self.pdf else 1)

    def _render(self, index, width, height, fit_width, zoom, fixed_scale=None, jpeg_preview=False):
        def scale(w, h):
            fit = fixed_scale or (width / w if fit_width else min(width / w, height / h))
            return min(fit * zoom, math.sqrt(12_000_000 / (w * h)), 16000 / max(w, h))

        if self.ebook:
            from ebooks import PAGE
            return self.source.render(index, scale(*PAGE))
        if self.pdf:
            page = self.source[index]
            try:
                bitmap = page.render(scale=scale(*page.get_size()))
                try:
                    return bitmap.to_pil().copy()
                finally:
                    bitmap.close()
            finally:
                page.close()
        from PIL import Image, ImageOps

        entry = self.entries[index]
        if entry.file_size > MAX_ENTRY:
            raise ValueError("La imagen supera el límite de 128 MB.")
        with self.source.open(entry) as stream, Image.open(stream) as original:
            if original.width * original.height > 80_000_000:
                raise ValueError("La resolución de esta imagen es demasiado grande.")
            if jpeg_preview and original.format == "JPEG":
                # JPEG can decode at a reduced resolution before allocating a full image.
                side = max(width, height)
                original.draft("RGB", (side, side))
            image = ImageOps.exif_transpose(original).convert("RGB")
        factor = scale(*image.size)
        if factor == 1:
            return image
        return image.resize(tuple(max(1, round(v * factor)) for v in image.size),
                            Image.Resampling.LANCZOS)

    def close(self):
        self.cache.clear()
        self.cache_bytes = 0
        self.source.close()
