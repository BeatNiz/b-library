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

    def test_live_balloon_fit_resize_overflow_and_project(self):
        from lettering import dialogue_fit, read_project, write_project

        ht = self.ht
        self.assertTrue(ht.open_document(self.source))
        original = ht.canvas.image.copy()
        initial_rect = [90., 70., 125., 55.]

        def check(dialog):
            dialog.show()
            self.app.processEvents()
            preview = dialog.preview
            blank_preview = preview.grab().toImage()
            dialog.size.setValue(32)
            dialog.text.setPlainText("Una traducción mucho más extensa que el texto original.")
            self.assertNotEqual(preview.grab().toImage(), blank_preview)
            fitted, clipped = preview.fit
            self.assertLess(fitted, 32)
            self.assertFalse(clipped)
            self.assertIn(f"{fitted} px", dialog.fit_status.text())
            dialog.auto_fit.setChecked(False)
            self.assertEqual(preview.fit, (32, True))
            self.assertIn("Desborde", dialog.fit_status.text())
            corner = preview.transform().map(preview.area.bottomRight()).toPoint()
            end = corner + QPointF(20, 15).toPoint()
            QTest.mousePress(preview, Qt.LeftButton, pos=corner)
            QTest.mouseMove(preview, end)
            QTest.mouseRelease(preview, Qt.LeftButton, pos=end)
            self.assertGreater(preview.area.width(), initial_rect[2])
            self.assertGreater(preview.area.height(), initial_rect[3])
            dialog.text.setPlainText("Sol")
            self.assertEqual(preview.fit, (32, False))
            self.assertNotIn("Desborde", dialog.fit_status.text())
            self.assertEqual(ht.canvas.image, original)
            return QDialog.Accepted

        with patch.object(LetterDialog, "exec", check):
            ht.letter(initial_rect)
        layer = ht.layers[0][0]
        self.assertFalse(layer["auto_fit"])
        self.assertEqual(dialogue_fit(layer), (32, False))
        applied = ht.canvas.image.copy()
        self.assertNotEqual(applied, original)

        def cancel(dialog):
            dialog.text.setPlainText("Descartar")
            dialog.auto_fit.setChecked(True)
            return QDialog.Rejected

        with patch.object(LetterDialog, "exec", cancel):
            ht.letter(layer["rect"], 0)
        self.assertEqual(ht.canvas.image, applied)
        ht.history.undo()
        self.assertEqual(ht.canvas.image, original)
        ht.history.redo()
        project = self.root / "Globo.bht"
        write_project(project, ht.book, 0, ht.layers)
        self.assertEqual(read_project(project)[3][0][0], layer)
        target = self.root / "Globo.cbz"
        self.assertTrue(export_comic(target, ht.book, ht.layers, lambda _: True))
        with closing(Book(target)) as book:
            self.assertEqual(page_image(book, 0).convertToFormat(applied.format()), applied)

    def test_shared_project_styles_across_pages_history_and_export(self):
        from ht_styles import StyleDialog
        from lettering import project_styles

        ht = self.ht
        self.assertTrue(ht.open_document(self.source))
        def add(key, rect):
            def link(dialog):
                dialog.text.setPlainText("Una voz")
                dialog.style_choice.setCurrentIndex(dialog.style_choice.findData(key))
                self.assertFalse(dialog.family.isEnabled())
                return QDialog.Accepted
            with patch.object(LetterDialog, "exec", link):
                ht.letter(rect)
        add("dialogue", [15, 10, 220, 60])
        add("shout", [15, 130, 220, 60])
        first_before = ht.canvas.image.copy()
        shout = ht.layers[0][1].copy()
        ht.show_page(1)
        add("dialogue", [15, 10, 220, 60])
        second_before = ht.canvas.image.copy()
        def edit(dialog):
            dialog.show()
            self.app.processEvents()
            dialog.size.setValue(24)
            dialog.spacing.setValue(145)
            dialog.align.setCurrentIndex(dialog.align.findData("left"))
            dialog.outline.setValue(2)
            dialog.set_color("color","#a41166")
            return QDialog.Accepted
        with patch.object(StyleDialog,"exec",edit):
            ht.edit_style("dialogue")
        definition = ht.styles["dialogue"].copy()
        second_after = ht.canvas.image.copy()
        self.assertNotEqual(second_before,second_after)
        self.assertEqual(ht.layers[0][1],shout)
        for page in (0,1):
            for key,value in definition.items():
                self.assertEqual(ht.layers[page][0][key], value)
        ht.history.undo()
        self.assertEqual(ht.canvas.image,second_before)
        ht.history.redo()
        self.assertEqual(ht.canvas.image,second_after)
        ht.show_page(0)
        first_after = ht.canvas.image.copy()
        self.assertNotEqual(first_after,first_before)
        project = self.root / "Estilos.bht"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(project),"")):
            self.assertTrue(ht.save())
        ht.close_document()
        self.assertTrue(ht.open_document(project))
        self.assertEqual(ht.styles["dialogue"],definition)
        self.assertEqual(ht.canvas.image,first_after)
        out = self.root / "Final.cbz"
        self.assertTrue(export_comic(out,ht.book,ht.layers,lambda _: True))
        with closing(Book(out)) as book:
            for i,image in enumerate((first_after,second_after)):
                self.assertEqual(page_image(book,i).convertToFormat(image.format()),image)
        def detach(dialog):
            self.assertEqual(dialog.style_choice.currentData(),"dialogue")
            dialog.style_choice.setCurrentIndex(0)
            return QDialog.Accepted
        with patch.object(LetterDialog,"exec",detach):
            ht.letter(ht.layers[0][0]["rect"],0)
        self.assertNotIn("style",ht.layers[0][0])
        self.assertEqual(ht.canvas.image,first_after)
        ht.history.undo()
        self.assertTrue(ht.open_document(self.source))
        self.assertEqual(ht.styles,project_styles())

    def test_legacy_project_opens_with_individual_globes(self):
        import json
        from lettering import project_styles

        layer = dict(kind="text", rect=[40, 50, 140, 80], font="Comic Neue",
                     size=24, color="#111111", text="Original")
        project = self.root / "Anterior.bht"
        project.write_text(json.dumps(dict(version=1, source=self.source.name, pages=2,
                                           page=0, layers={"0": [layer]})), "utf8")
        self.assertTrue(self.ht.open_document(project))
        self.assertEqual(self.ht.styles, project_styles())
        self.assertEqual(self.ht.layers[0][0], layer)
        self.assertTrue(self.ht.save())
        self.assertEqual(read_project(project)[3][0][0], layer)

    def test_page_script_order_navigation_review_and_export(self):
        ht = self.ht
        self.window.db.execute("INSERT INTO reading_modes VALUES(?,1,0)", (str(self.source),))
        self.window.db.commit()
        self.window.show()
        QTest.mouseClick(self.window.ht_tab, Qt.LeftButton)
        self.assertTrue(ht.open_document(self.source))
        self.assertEqual(ht.script_direction, "rtl")
        def add(text, rect):
            ht.change(dict(kind="text", font="Comic Neue", size=12,
                           color="#171717", text=text, rect=rect))
        add("Abajo", [20, 130, 64, 28])
        ht.change(dict(kind="mask", rect=[5, 5, 8, 8], color="#ffffff"))
        add("Izquierda", [20, 25, 64, 28])
        add("Derecha", [200, 22, 64, 28])
        original_order = [layer["kind"] for layer in ht.layers[0]]
        ht.script_button.click()
        self.app.processEvents()
        script = ht.script
        self.assertEqual(script.keys, [3, 2, 0])
        script.direction.setCurrentIndex(0)
        self.assertEqual(script.keys, [2, 3, 0])
        row = script.rows.item(1)
        QTest.mouseClick(script.rows.viewport(), Qt.LeftButton,
                         pos=script.rows.visualItemRect(row).center())
        self.assertEqual(ht.canvas.script_active, 3)
        self.assertGreater(ht.canvas.zoom, 1)
        self.assertTrue(ht.canvas.viewport().rect().contains(ht.canvas.mapFromScene(QPointF(232, 36))))
        row.setCheckState(Qt.Checked)
        self.assertTrue(ht.layers[0][3]["reviewed"])
        self.assertIn("1 de 3", script.status.text())
        script.up.click()
        self.assertEqual(script.keys,[3, 2, 0])
        self.assertEqual([layer["kind"] for layer in ht.layers[0]], original_order)
        ht.history.undo()
        self.assertEqual(script.keys,[2, 3, 0])
        ht.history.redo()
        def rewrite(dialog):
            dialog.text.setPlainText("Nueva traducción")
            return QDialog.Accepted
        with patch.object(LetterDialog,"exec",rewrite):
            ht.letter(ht.layers[0][3]["rect"],3)
        self.assertFalse(ht.layers[0][3].get("reviewed"))
        self.assertEqual(script.keys,[3, 2, 0])
        ht.history.undo()
        self.assertTrue(ht.layers[0][3]["reviewed"])
        ht.show_page(1)
        self.assertFalse(script.keys)
        add("Segunda", [10,10,80,25])
        self.assertEqual(script.rows.count(),1)
        self.assertEqual(script.rows.item(0).checkState(),Qt.Unchecked)
        ht.show_page(0)
        picture = ht.canvas.image.copy()
        project = self.root / "Guion.bht"
        with patch.object(QFileDialog,"getSaveFileName",return_value=(str(project),"")):
            self.assertTrue(ht.save())
        ht.close_document()
        self.assertTrue(ht.open_document(project))
        self.assertEqual(script.keys,[3, 2, 0])
        self.assertEqual(script.rows.item(0).checkState(),Qt.Checked)
        self.assertEqual(ht.script_direction,"ltr")
        output = self.root / "Guion.cbz"
        self.assertTrue(export_comic(output,ht.book,ht.layers,lambda _:True))
        with closing(Book(output)) as book:
            self.assertEqual(page_image(book,0).convertToFormat(picture.format()),picture)
        script.auto.click()
        self.assertEqual(script.keys,[2,3,0])
        ht.script_button.click()
        self.assertFalse(ht.canvas.script_boxes)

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
            dialog = LetterDialog(ht, None, [10, 10, 100, 50])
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
