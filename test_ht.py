import io
import os
import tempfile
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw
from PySide6.QtCore import QPointF, QRectF, QSettings, Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QInputDialog, QMenu, QMessageBox

from books import Book
from ht_editor import LetterDialog
from lettering import export_comic, page_image, read_project
from reader import Reader


class StudioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=workspace.name))
        self.enterContext(
            patch(
                "collection.QSettings",
                return_value=QSettings(str(self.root / "settings.ini"), QSettings.IniFormat),
            )
        )
        self.window = Reader()
        self.ht = self.window.ht
        self.addCleanup(self.window.close)
        self.addCleanup(self.ht.history.setClean)
        self.source = self.root / "Original.cbz"
        img = Image.new("RGB", (320, 240), "white")
        ImageDraw.Draw(img).rectangle((110, 85, 180, 115), fill="black")
        stream = io.BytesIO()
        img.save(stream, format="PNG")
        self.png = stream.getvalue()
        with zipfile.ZipFile(self.source, "w") as archive:
            for i in (1, 2):
                archive.writestr(f"{i}.png", self.png)

    def test_editor_entry_cleanup_lettering_and_export(self):
        w, ht = self.window, self.ht
        w.show()
        QTest.mouseClick(w.ht_tab, Qt.LeftButton)
        self.app.processEvents()
        self.assertIs(w.tabs.currentWidget(), ht)
        self.assertGreater(
            w.ht_tab.mapTo(w.tabs, w.ht_tab.rect().topLeft()).x(),
            w.tabs.tabBar().geometry().right(),
        )
        w.tabs.setCurrentWidget(w.collection)
        menu = QMenu()
        w.collection.fill_actions(menu, [str(self.source)])
        next(a for a in menu.actions() if a.text() == "Abrir en HT…").trigger()
        self.app.processEvents()
        self.assertTrue(ht.canvas.isVisible())
        cv = ht.canvas

        def drag(x, y, endx, endy):
            a, b = (cv.mapFromScene(QPointF(px, py)) for px, py in ((x, y), (endx, endy)))
            QTest.mousePress(cv.viewport(), Qt.LeftButton, pos=a)
            QTest.mouseMove(cv.viewport(), b)
            QTest.mouseRelease(cv.viewport(), Qt.LeftButton, pos=b)

        ht.choose_tool("sample")
        QTest.mouseClick(cv.viewport(), Qt.LeftButton, pos=cv.mapFromScene(QPointF(15, 15)))
        self.assertEqual(cv.color, "#ffffff")
        self.assertEqual(cv.mode, "mask")
        drag(80, 65, 212, 145)
        self.assertEqual(cv.image.pixelColor(150, 100).name(), "#ffffff")
        ht.history.undo()
        self.assertEqual(cv.image.pixelColor(150, 100).name(), "#000000")
        ht.history.redo()
        ht.choose_tool("brush")
        ht.set_color("#66aa99")
        drag(20, 45, 65, 45)
        self.assertEqual(cv.image.pixelColor(40, 45).name(), "#66aa99")
        ht.choose_tool("text")

        def enter(dialog):
            dialog.family.setCurrentText("Comic Neue")
            dialog.text.setPlainText("¡Hola!")
            dialog.accept()
            return dialog.result()

        with patch.object(LetterDialog, "exec", enter):
            drag(80, 65, 212, 145)
        self.assertEqual(ht.layers[0][-1]["text"], "¡Hola!")

        def edit(dialog):
            dialog.text.setPlainText("¿Qué tal?")
            dialog.accept()
            return dialog.result()

        with patch.object(LetterDialog, "exec", edit):
            QTest.mouseClick(cv.viewport(), Qt.LeftButton, pos=cv.mapFromScene(QPointF(140, 100)))
        self.assertEqual(ht.layers[0][-1]["text"], "¿Qué tal?")
        self.assertTrue(
            any(
                cv.image.pixelColor(x, y).red() < 100
                for x in range(88, 206)
                for y in range(70, 140)
            )
        )
        original = self.source.read_bytes()
        project = self.root / "Edición.bht"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(project), "")):
            self.assertTrue(ht.save())
        ht.page.setValue(2)
        self.assertEqual(cv.image.pixelColor(150, 100).name(), "#000000")
        ht.close_document()
        self.assertTrue(ht.open_document(project))
        self.assertEqual(ht.layers[0][-1]["font"], "Comic Neue")
        result = self.root / "Español.cbz"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(result), "")):
            ht.export()
        with closing(Book(result)) as book:
            self.assertEqual(book.count, 2)
            rendered = page_image(book, 0)
            self.assertEqual(rendered.convertToFormat(cv.image.format()), cv.image)
            self.assertEqual(book.source.read(book.entries[1]), self.png)
        cbr = self.root / "Español.cbr"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(cbr), "Cómic CBR (*.cbr)")):
            ht.export()
        self.assertTrue(ht.open_document(cbr))
        self.assertEqual(ht.book.count, 2)
        self.assertEqual(page_image(ht.book, 0).convertToFormat(rendered.format()), rendered)
        self.assertEqual(ht.book.source.read(ht.book.entries[1]), self.png)
        self.assertEqual(self.source.read_bytes(), original)

    def test_cancel_safety_fonts_and_pdf(self):
        ht = self.ht
        pdf = self.root / "Prueba.pdf"
        Image.new("RGB", (160, 120), "white").save(pdf, "PDF", resolution=72)
        self.assertTrue(ht.open_document(pdf))
        self.assertEqual(ht.base.width(), 320)
        ht.region(QRectF(10, 10, 40, 20))
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel):
            self.assertFalse(ht.open_document(self.source))
        self.assertEqual(ht.book.path, pdf)
        result = self.root / "Existente.cbz"
        result.write_bytes(b"anterior")
        self.assertFalse(export_comic(result, ht.book, ht.layers, lambda i: i == 0))
        self.assertEqual(result.read_bytes(), b"anterior")
        self.assertTrue(export_comic(result, ht.book, ht.layers, lambda _: True))
        with closing(Book(result)) as book:
            with self.assertRaises(ValueError):
                export_comic(result, book, {}, lambda _: True)
        available = QFontDatabase.families()
        self.assertIn("Bangers", ht.fonts)
        if len(available) >= 10:
            self.assertEqual(len(ht.fonts), 10)
        extra = next((f for f in available if f not in ht.fonts), None)
        if extra:
            dialog = LetterDialog(ht, None)
            with patch.object(QInputDialog, "getItem", return_value=(extra, True)):
                dialog.add_font()
            self.assertEqual(dialog.family.currentText(), extra)
            self.assertIn(extra, ht.settings.value("ht/fonts", [], type=list))
        invalid = self.root / "Mal.bht"
        invalid.write_text(
            '{"version":1,"source":"Prueba.pdf","pages":1,"page":0,"layers":{"0":[{}]}}', "utf8"
        )
        with self.assertRaises(ValueError):
            read_project(invalid)
