"""Lectura paginada de EPUB, FictionBook y texto sin servicios externos."""
from base64 import b64decode
from bisect import bisect_right
from html import escape
from io import BytesIO
import posixpath
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from PIL import Image, UnidentifiedImageError
from PySide6.QtCore import QRectF, QSizeF, Qt
from PySide6.QtGui import QAbstractTextDocumentLayout, QFont, QImage, QPainter, QPalette, QTextDocument
from PySide6.QtWidgets import QApplication

PAGE = (640, 900)
MARGIN = 34
MAX_TEXT = 32 * 1024**2
MAX_IMAGE = 32 * 1024**2
XLINK = "{http://www.w3.org/1999/xlink}href"


def tag(node):
    return node.tag.rsplit("}", 1)[-1]


def member(current, href):
    url = urlsplit(href)
    if url.scheme or url.netloc or not url.path:
        return ""
    return posixpath.normpath(posixpath.join(posixpath.dirname(current), unquote(url.path)))


class LocalDocument(QTextDocument):
    def loadResource(self, kind, url):
        # Documents may use only the images explicitly registered from the book.
        raw = self.images.get(url.toString())
        if kind != QTextDocument.ImageResource or raw is None:
            return None
        with Image.open(BytesIO(raw)) as source:
            source.thumbnail((1144, 1664))
            rgba = source.convert("RGBA")
            return QImage(rgba.tobytes(), *rgba.size, QImage.Format_RGBA8888).copy()


class Ebook:
    def __init__(self, path):
        self.app = QApplication.instance() or QApplication([])
        self.docs = []
        self.ends = []
        self.bytes_read = 0
        self.cover_image = None
        if path.suffix.lower() == ".epub":
            self.read_epub(path)
        else:
            if path.stat().st_size > MAX_TEXT:
                raise ValueError("El libro supera el límite de texto de 32 MB.")
            raw = path.read_bytes()
            if path.suffix.lower() == ".fb2":
                self.read_fb2(raw)
            else:
                if raw.startswith((b'\xff\xfe', b'\xfe\xff')):
                    value = raw.decode("utf-16")
                else:
                    try:
                        value = raw.decode("utf-8-sig")
                    except UnicodeDecodeError:
                        value = raw.decode("cp1252", errors="replace")
                if value.strip():
                    self.add(value, plain=True)
        self.count = self.ends[-1] if self.ends else 0

    def add(self, value, images=(), plain=False):
        doc = LocalDocument()
        font = QFont("Georgia")
        font.setPixelSize(20)
        doc.setDefaultFont(font)
        doc.setDocumentMargin(MARGIN)
        doc.setPageSize(QSizeF(*PAGE))
        doc.images = {name: raw for name, raw, _ in images}
        if plain:
            doc.setPlainText(value)
        else:
            doc.setHtml(value)
        if not doc.isEmpty():
            self.docs.append(doc)
            self.ends.append((self.ends[-1] if self.ends else 0) + doc.pageCount())

    def markup(self, root, image_bytes):
        images = {}
        def walk(node):
            name = tag(node).lower()
            if name in {"script", "head", "style", "object", "iframe", "binary"}:
                return ""
            if name in {"img", "image"}:
                href = node.get("src") or node.get(XLINK) or node.get("href", "")
                if href not in images:
                    raw = image_bytes(href)
                    if not raw:
                        return escape(node.get("alt", ""))
                    try:
                        with Image.open(BytesIO(raw)) as source:
                            if source.width * source.height > 80_000_000:
                                raise ValueError("La ilustración es demasiado grande.")
                            size = source.size
                    except UnidentifiedImageError:
                        return escape(node.get("alt", ""))
                    images[href] = (f"image-{len(images)}", raw, size)
                key, _, (width, height) = images[href]
                ratio = min(1, (PAGE[0]-2*MARGIN)/width, (PAGE[1]-2*MARGIN-18)/height)
                return f'<img src="{key}" width="{max(1,int(width*ratio))}" height="{max(1,int(height*ratio))}">'
            inner = escape(node.text or "") + "".join(walk(c) + escape(c.tail or "") for c in node)
            name = {"title":"h2", "subtitle":"h3", "emphasis":"em", "strong":"b",
                    "v":"p", "stanza":"div", "section":"div", "empty-line":"br"}.get(name, name)
            if name in {"br", "hr"}:
                return f"<{name}>"
            if name in {"p","div","h1","h2","h3","h4","h5","h6","b","em","i","u","blockquote",
                        "table","tr","td","th","ul","ol","li","pre","sup","sub"}:
                return f"<{name}>{inner}</{name}>"
            return inner
        value = walk(root)
        self.add(value, images.values())

    def read_epub(self, path):
        with ZipFile(path) as archive:
            def read(name, limit):
                info = archive.getinfo(name)
                if info.file_size > limit or self.bytes_read + info.file_size > 256 * 1024**2:
                    raise ValueError("El EPUB supera el límite de contenido descomprimido.")
                self.bytes_read += info.file_size
                return archive.read(info)
            container = ET.fromstring(read("META-INF/container.xml", MAX_TEXT))
            package = container.find(".//{*}rootfile")
            if package is None:
                raise ValueError("El EPUB carece de índice de contenido.")
            opf = package.attrib["full-path"]
            root = ET.fromstring(read(opf, MAX_TEXT))
            manifest = {n.get("id"): member(opf, n.get("href","")) for n in root.findall(".//{*}manifest/{*}item")}
            cover_id = next((n.get("content") for n in root.findall(".//{*}metadata/{*}meta")
                             if n.get("name") == "cover"), None)
            cover_name = next((member(opf, n.get("href", "")) for n in root.findall(".//{*}manifest/{*}item")
                               if "cover-image" in n.get("properties", "").split()), manifest.get(cover_id))
            if cover_name in archive.NameToInfo:
                try:
                    with Image.open(BytesIO(read(cover_name, MAX_IMAGE))) as cover:
                        if cover.width * cover.height <= 80_000_000:
                            cover.thumbnail((300, 370))
                            self.cover_image = cover.convert("RGB")
                except OSError:
                    pass
            for ref in root.findall(".//{*}spine/{*}itemref"):
                current = manifest.get(ref.get("idref"))
                if not current or ref.get("linear") == "no":
                    continue
                def image_bytes(href):
                    name = member(current, href)
                    return read(name, MAX_IMAGE) if name in archive.NameToInfo else None
                try:
                    self.markup(ET.fromstring(read(current, MAX_TEXT)), image_bytes)
                except ET.ParseError as exc:
                    raise ValueError("Capítulo EPUB ilegible. Comprueba que el libro sea válido y esté libre de DRM.") from exc

    def read_fb2(self, raw):
        root = ET.fromstring(raw)
        binaries = {n.get("id"): n.text or "" for n in root.findall("{*}binary")}
        def image_bytes(href):
            value = binaries.get(href.removeprefix("#"))
            return b64decode(value) if value else None
        cover = root.find(".//{*}title-info/{*}coverpage")
        if cover is not None:
            self.markup(cover, image_bytes)
        for body in root.findall("{*}body"):
            self.markup(body, image_bytes)

    def render(self, index, factor):
        chapter = bisect_right(self.ends, index)
        page = index - (self.ends[chapter-1] if chapter else 0)
        image = QImage(max(1, round(PAGE[0]*factor)), max(1, round(PAGE[1]*factor)), QImage.Format_RGB32)
        image.fill(Qt.white)
        painter = QPainter(image)
        try:
            painter.scale(image.width()/PAGE[0], image.height()/PAGE[1])
            painter.translate(0, -page * PAGE[1])
            context = QAbstractTextDocumentLayout.PaintContext()
            context.palette.setColor(QPalette.Text, Qt.black)
            context.clip = QRectF(0, page * PAGE[1], *PAGE)
            self.docs[chapter].documentLayout().draw(painter, context)
        finally:
            painter.end()
        return Image.fromqimage(image).convert("RGB")

    def close(self):
        self.docs.clear()
