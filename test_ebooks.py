import io
import tarfile
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from zipfile import ZipFile

from PIL import Image, ImageStat
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication

from books import Book
from cover_worker import render_cover


class EbookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        QFontDatabase.addApplicationFont(str(Path(__file__).parent / "assets/fonts/comicneue/ComicNeue-Regular.ttf"))

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        out = io.BytesIO()
        Image.new("RGB", (400, 600), "red").save(out, "PNG")
        self.png = out.getvalue()

    def test_epub_spine_local_images_and_worker_cover(self):
        path = self.root / "Manga.EPUB"
        with ZipFile(path, "w") as z:
            z.writestr("META-INF/container.xml", '<container><rootfiles><rootfile full-path="OPS/book.opf"/></rootfiles></container>')
            z.writestr("OPS/book.opf", '<package><manifest><item id="text" href="a.xhtml"/><item id="cover" href="sub/z.xhtml"/></manifest><spine><itemref idref="cover"/><itemref idref="text"/></spine></package>')
            z.writestr("OPS/sub/z.xhtml", '<html><body><img src="../arte%201.png"/></body></html>')
            z.writestr("OPS/arte 1.png", self.png)
            z.writestr("OPS/a.xhtml", "<html><body><p>Segundo capítulo</p></body></html>")
        with closing(Book(path)) as b:
            self.assertEqual(b.count, 2)
            self.assertGreater(ImageStat.Stat(b.cover()).mean[0] - ImageStat.Stat(b.cover()).mean[1], 50)
            self.assertNotEqual(b.thumbnail(0).tobytes(), b.thumbnail(1).tobytes())
        self.assertTrue(render_cover(path).startswith(b"\xff\xd8"))

    def test_text_pages_and_fb2(self):
        path = self.root / "Novela.txt"
        path.write_text("Línea con acento.\n" * 240, encoding="utf-16")
        with closing(Book(path)) as b:
            self.assertGreater(b.count, 3)
            self.assertLess(b.thumbnail(2).convert("L").getextrema()[0], 245)
            count = b.count
        with closing(Book(path)) as b:
            self.assertEqual(b.count, count)
        fb = self.root / "Novela.fb2"
        fb.write_text('<FictionBook xmlns="urn:fictionbook"><body><section><title>Una novela</title><p>Escena uno.</p></section></body></FictionBook>',encoding="utf8")
        self.assertTrue(render_cover(fb))

    def test_cbt_uses_natural_page_order(self):
        path = self.root / "Serie.cbt"
        with tarfile.open(path, "w") as archive:
            for name in ("10.png", "2.png"):
                info = tarfile.TarInfo(name)
                info.size = len(self.png)
                archive.addfile(info, io.BytesIO(self.png))
        with closing(Book(path)) as b:
            self.assertEqual([e.filename for e in b.entries], ["2.png", "10.png"])
            self.assertEqual(b.cover().getpixel((0, 0)), (255, 0, 0))


    def test_cb7_reopens_nested_members(self):
        from py7zr import SevenZipFile
        path = self.root / "Tomo.cb7"
        with SevenZipFile(path, "w") as archive:
            archive.writestr(self.png, "Tomo/10.png")
            archive.writestr(self.png, "Tomo/2.png")
        with closing(Book(path)) as book:
            self.assertEqual(book.count, 2)
            for index in (1, 0, 1):
                self.assertEqual(book.thumbnail(index).getpixel((0, 0)), (255, 0, 0))
