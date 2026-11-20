import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from PIL import Image
from PySide6.QtWidgets import QApplication

from books import Book
from conversion import ConversionCancelled, collect_images, convert
from image_converter import ImageConverter


class ConverterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_folder_import_order_and_editing(self):
        chapter = self.root / "Capítulo"
        chapter.mkdir()
        for path in [chapter / "2.JPG", chapter / "10.PNG", self.root / "1.webp", self.root / "nota.txt"]:
            path.touch()
        self.assertEqual(collect_images([self.root], False), [self.root / "1.webp"])
        page = ImageConverter()
        page.add_paths([self.root, chapter])
        page.add_paths([chapter / "2.JPG"])
        self.assertEqual([Path(p).name for p in page.paths()], ["1.webp", "2.JPG", "10.PNG"])
        page.pages.setCurrentItem(page.pages.topLevelItem(2))
        page.up.click()
        self.assertEqual([Path(p).name for p in page.paths()], ["1.webp", "10.PNG", "2.JPG"])
        page.remove.click()
        self.assertEqual([Path(p).name for p in page.paths()], ["1.webp", "2.JPG"])

    def test_all_formats_open_with_original_order_and_orientation(self):
        transparent = self.root / "10.png"
        page = Image.new("RGBA", (60, 40), (0, 0, 0, 0))
        page.paste("red", (30, 0, 60, 40))
        page.save(transparent)
        rotated = self.root / "2.jpg"
        exif = Image.Exif()
        exif[274] = 6
        Image.new("RGB", (75, 50), "blue").save(rotated, exif=exif)
        for ext in ("cbz", "cbr", "pdf"):
            with self.subTest(ext=ext):
                target = self.root / f"Libro.{ext}"
                done = []
                convert([transparent, rotated], target, done.append)
                self.assertEqual(done, [1, 2])
                with closing(Book(target)) as book:
                    self.assertEqual(book.count, 2)
                    first = book.render(0, 60, 40, False, 1)
                    self.assertEqual(first.size, (60, 40))
                    self.assertGreater(first.getpixel((45, 20))[0], 240)
                    if ext == "pdf":
                        self.assertEqual(first.getpixel((15, 20))[:3], (255, 255, 255))
                    second = book.render(1, 50, 75, False, 1)
                    self.assertEqual(second.size, (50, 75))
                    self.assertGreater(second.getpixel((25, 30))[2], 240)

    def test_other_image_formats(self):
        sources = []
        for ext in ("gif", "tiff", "avif", "jfif", "bmp", "webp"):
            page = self.root / ("page." + ext)
            Image.new("RGB", (64, 55), "green").save(page)
            sources.append(page)
        dest = self.root / "Otros.cbr"
        convert(sources, dest)
        with closing(Book(dest)) as book:
            for i in range(len(sources)):
                self.assertGreater(book.render(i, 64, 55, False, 1).getpixel((10, 10))[1], 90)

    def test_failure_and_cancel_preserve_destination(self):
        good = self.root / "ok.png"
        Image.new("RGB", (30, 50)).save(good)
        bad = self.root / "error.png"
        bad.write_bytes(b"invalid")
        for ext in ("cbz", "cbr", "pdf"):
            dest = self.root / ("existente." + ext)
            dest.write_bytes(b"original")
            with self.assertRaisesRegex(ValueError, bad.name):
                convert([good, bad], dest)
            self.assertEqual(dest.read_bytes(), b"original")
            done = []
            with self.assertRaises(ConversionCancelled):
                convert([good, good], dest, done.append, lambda: bool(done))
            self.assertEqual(dest.read_bytes(), b"original")
            self.assertFalse(list(self.root.glob("*.tmp")))
