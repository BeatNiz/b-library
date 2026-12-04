"""Round-trip tests for PDF Editor, including device coordinates on rotated pages."""

import os
from contextlib import closing
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pypdfium2 as pdfium
from PySide6.QtCore import QPoint, QSettings, Qt
from PySide6.QtGui import QFont, QFontDatabase, QPainter, QPdfWriter
from PySide6.QtPrintSupport import QPrinter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMenu, QMessageBox

from pdf_document import annotations, find_on_page, save_copy
from reader import Reader


def make_pdf(target):
    writer = QPdfWriter(str(target))
    writer.setResolution(72)
    painter = QPainter(writer)
    painter.setFont(QFont("Comic Neue", 22))
    painter.drawText(55, 105, "Viaje lunar")
    writer.newPage()
    painter.drawText(55, 105, "Segundo viaje")
    painter.end()


class PdfEditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        QFontDatabase.addApplicationFont(str(Path(__file__).parent / "assets/fonts/comicneue/ComicNeue-Regular.ttf"))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=tmp.name))
        self.enterContext(
            patch(
                "collection.QSettings",
                return_value=QSettings(str(self.root / "settings.ini"), QSettings.IniFormat),
            )
        )
        self.w = Reader()
        self.pe = self.w.pe
        self.addCleanup(self.w.close)
        self.addCleanup(self.pe.release)
        self.source = self.root / "lectura.pdf"
        make_pdf(self.source)

    def test_tab_search_select_annotate_rotate_move_and_save(self):
        w, pe = self.w, self.pe
        w.show()
        self.app.processEvents()
        self.assertGreater(w.pe_tab.x(), w.ht_tab.x())
        QTest.mouseClick(w.pe_tab, Qt.LeftButton)
        self.assertIs(w.tabs.currentWidget(), pe)
        w.tabs.setCurrentWidget(w.collection)
        menu = QMenu()
        w.collection.fill_actions(menu, [str(self.source)])
        next(a for a in menu.actions() if a.text() == "Abrir en PE…").trigger()
        self.assertIs(w.tabs.currentWidget(), pe)
        self.app.processEvents()
        original = self.source.read_bytes()
        pe.query.setText("viaje")
        for _ in range(30):
            if len(pe.hits) == 2:
                break
            QTest.qWait(25)
        self.assertEqual([i for i, _ in pe.hits], [0, 1])
        pe.next_hit.click()
        self.assertEqual(pe.index, 1)
        pe.prev_hit.click()
        boxes = pe.hits[0][1]
        bounds = (
            min(b[0] for b in boxes),
            min(b[1] for b in boxes),
            max(b[2] for b in boxes),
            max(b[3] for b in boxes),
        )
        pe.rotate()
        self.assertEqual(pe.page.get_rotation(), 90)
        left, bottom, right, top = bounds
        start = QPoint(*pe.canvas.mapping.to_bitmap(left - 2, top + 2))
        end = QPoint(*pe.canvas.mapping.to_bitmap(right + 2, bottom - 2))

        def drag():
            QTest.mousePress(pe.canvas, Qt.LeftButton, pos=start)
            QTest.mouseMove(pe.canvas, end)
            QTest.mouseRelease(pe.canvas, Qt.LeftButton, pos=end)

        drag()
        self.assertIn("Viaje", pe.selected_text)
        pe.mode.setCurrentText("Resaltar")
        drag()
        pe.mode.setCurrentText("Nota")
        with patch.object(
            QInputDialog, "getMultiLineText", return_value=("Revisión número uno", True)
        ):
            QTest.mouseClick(pe.canvas, Qt.LeftButton, pos=end)
        self.assertEqual([s for _, s in annotations(pe.page)], ["Resaltado", "Revisión número uno"])
        with patch.object(QInputDialog, "getInt", return_value=(2, True)):
            pe.move()
        self.assertEqual(pe.index, 1)
        target = self.root / "copia.pdf"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")):
            self.assertTrue(pe.save())
        self.assertFalse(pe.dirty)
        self.assertEqual(self.source.read_bytes(), original)
        with closing(pdfium.PdfDocument(target)) as copy, closing(copy[1]) as page:
            self.assertEqual(len(copy), 2)
            self.assertEqual(page.get_rotation(), 90)
            self.assertTrue(find_on_page(page, "Viaje lunar"))
            self.assertEqual(annotations(page)[1][1], "Revisión número uno")
        printer = QPrinter()
        printer.setOutputFormat(QPrinter.PdfFormat)
        printed = self.root / "impreso.pdf"
        printer.setOutputFileName(str(printed))
        printer.setFromTo(2, 2)
        pe.print_pages(printer)
        with closing(pdfium.PdfDocument(printed)) as printed_doc:
            self.assertEqual(len(printed_doc), 1)

    def test_group_organizer_history_and_saved_copy(self):
        pe = self.pe
        self.assertTrue(pe.open_document(self.source))
        pe.insert_blank()
        pe.insert_blank()
        pe.goto(0)
        pe.thumbs.item(2).setSelected(True)
        self.assertEqual(pe.selected_pages(), [0, 2])
        pe.rotate()
        self.assertEqual(pe.selected_pages(), [0, 2])
        pe.drop_pages(4)
        self.assertEqual(pe.selected_pages(), [2, 3])
        with closing(pe.doc[2]) as moved:
            self.assertTrue(find_on_page(moved, "Viaje lunar"))
            self.assertEqual(moved.get_rotation(), 90)
        target = self.root / "ordenado.pdf"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")):
            self.assertTrue(pe.save())
        pe.undo_action.trigger()
        self.assertTrue(pe.dirty)
        with closing(pe.doc[0]) as page:
            self.assertTrue(find_on_page(page, "Viaje lunar"))
        pe.redo_action.trigger()
        self.assertFalse(pe.dirty)
        pe.undo_action.trigger()
        pe.undo_action.trigger()
        with closing(pe.doc[0]) as page:
            self.assertEqual(page.get_rotation(), 0)
        pe.insert_blank()
        self.assertFalse(pe.redo_action.isEnabled())

    def test_crop_and_split_preview_order_history_and_round_trip(self):
        from pdf_crop import CropDialog
        pe = self.pe
        self.assertTrue(pe.open_document(self.source))
        original_size = pe.page.get_size()

        def choose(dialog):
            dialog.mode.setCurrentIndex(1)
            dialog.scope.setCurrentIndex(4)
            dialog.ranges.setText("1")
            dialog.margins[0].setValue(10)
            dialog.cut.setValue(40)
            dialog.manga.setChecked(True)
            self.assertEqual(dialog.images[0][0].text(), "1 · derecha")
            self.assertFalse(dialog.images[0][1].pixmap().isNull())
            return CropDialog.DialogCode.Accepted

        with patch.object(CropDialog, "exec", choose):
            pe.crop_or_split()
        self.assertEqual(len(pe.doc), 3)
        w, h = original_size
        self.assertAlmostEqual(pe.page.get_width(), w * .9 * .6, places=2)
        with closing(pe.doc[1]) as second:
            self.assertAlmostEqual(second.get_width(), w * .9 * .4, places=2)
        with closing(pe.doc[2]) as last:
            self.assertTrue(find_on_page(last, "Segundo viaje"))
        pe.undo_action.trigger()
        self.assertEqual(pe.page.get_size(), original_size)
        self.assertEqual(len(pe.doc), 2)
        pe.redo_action.trigger()
        dest = self.root / "dividido.pdf"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(dest), "")):
            self.assertTrue(pe.save())
        with closing(pdfium.PdfDocument(dest)) as saved, closing(saved[0]) as right:
            self.assertAlmostEqual(right.get_width(), w * .54, places=2)
            self.assertGreater(right.get_bbox()[0], 0)

    def test_crop_matches_preview_for_rotated_offset_pages(self):
        from pdf_crop import crop_pages
        from pdf_document import render_page
        from PySide6.QtGui import QColor
        artist = QPdfWriter(str(self.source))
        artist.setResolution(72)
        painter = QPainter(artist)
        for x, y, color in ((0, 0, "red"), (220, 0, "blue"), (0, 300, "yellow"), (220, 300, "green")):
            painter.fillRect(x, y, 220, 300, QColor(color))
        painter.end()
        del artist
        area = (.05, .15, .62, .82)
        for rotation in (0, 90, 180, 270):
            with self.subTest(rotation=rotation), closing(pdfium.PdfDocument(self.source)) as doc:
                with closing(doc[0]) as page:
                    page.set_cropbox(30, 280, 430, 790)
                    page.set_rotation(rotation)
                with closing(doc[0]) as page:
                    before, _ = render_page(page, 1)
                crop_pages(doc, [0], [area])
                with closing(doc[0]) as page:
                    after, _ = render_page(page, 1)
                for x in (.2, .7):
                    for y in (.15, .55, .9):
                        bx = int(before.width() * (area[0] + x * (area[2]-area[0])))
                        by = int(before.height() * (area[1] + y * (area[3]-area[1])))
                        self.assertEqual(before.pixelColor(bx, by),
                                         after.pixelColor(int(after.width()*x), int(after.height()*y)))

    def test_local_ocr_searchable_copy_cancel_and_undo(self):
        from PIL import Image, ImageDraw, ImageFont
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QDialog
        from pdf_ocr import OcrOptions, OcrProgress
        from pdf_ocr_worker import languages
        if not languages():
            self.skipTest("Windows no tiene idiomas OCR instalados.")
        pe = self.pe
        scanned = self.root / "escaneado.pdf"
        scan = Image.new("RGB", (1200, 350), "white")
        ImageDraw.Draw(scan).text((50, 90), "123456789", fill="black",
                                  font=ImageFont.truetype("arial.ttf", 80))
        scan.save(scanned, resolution=180, save_all=True, append_images=[scan])
        native = self.root / "mixto.pdf"
        with closing(pdfium.PdfDocument(scanned)) as doc, closing(pdfium.PdfDocument(self.source)) as other:
            doc.import_pages(other, [0])
            doc.save(native)
        self.assertTrue(pe.open_document(native))

        def choose(dialog):
            dialog.scope.setCurrentIndex(2)
            dialog.ranges.setText("2,3")
            return QDialog.Accepted

        def cancel(dialog):
            dialog.worker.started.connect(lambda: QTimer.singleShot(0, dialog.reject))
            return QDialog.exec(dialog)

        with patch.object(OcrOptions, "exec", choose), patch.object(OcrProgress, "exec", cancel):
            pe.ocr()
        self.assertFalse(pe.undo_stack)
        self.assertFalse(pe.dirty)
        with patch.object(OcrOptions, "exec", choose):
            pe.ocr()
        self.assertTrue(pe.dirty)
        self.assertIn("Con texto previo: 1", pe.status.text())
        target = self.root / "buscable.pdf"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")):
            self.assertTrue(pe.save())
        with (closing(pdfium.PdfDocument(target)) as saved, closing(saved[0]) as first,
              closing(saved[1]) as recognized, closing(saved[2]) as original_text):
            self.assertFalse(find_on_page(first, "123456789"))
            self.assertTrue(find_on_page(recognized, "123456789"))
            self.assertTrue(find_on_page(original_text, "Viaje lunar"))
            with closing(first.render()) as a, closing(recognized.render()) as b:
                self.assertEqual(a.to_pil().tobytes(), b.to_pil().tobytes())
        pe.undo_action.trigger()
        with closing(pe.doc[1]) as second:
            self.assertFalse(find_on_page(second, "123456789"))
        pe.redo_action.trigger()
        with closing(pe.doc[1]) as second:
            self.assertTrue(find_on_page(second, "123456789"))

    def test_import_blank_and_export_page_ranges(self):
        pe = self.pe
        original = self.source.read_bytes()
        donor = self.root / "origen.pdf"
        make_pdf(donor)
        self.assertTrue(pe.open_document(self.source))
        w = self.w
        w.select_pdf_editor()
        menu = {action.text(): action for action in pe.more.menu().actions()}
        with (patch.object(QFileDialog, "getOpenFileName", return_value=(str(donor), "")),
              patch.object(QInputDialog, "getText", return_value=("2", True)),
              patch.object(QInputDialog, "getInt", return_value=(1, True))):
            menu["Insertar páginas de otro PDF…"].trigger()
        self.assertEqual(len(pe.doc), 3)
        with closing(pe.doc[0]) as page:
            self.assertTrue(find_on_page(page, "Segundo viaje"))
        menu["Insertar página en blanco"].trigger()
        self.assertEqual((pe.index, len(pe.doc)), (1, 4))
        target = self.root / "páginas.pdf"
        with (patch.object(QInputDialog, "getText", return_value=("3-4,1,3", True)),
              patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), ""))):
            menu["Exportar páginas…"].trigger()
        self.assertTrue(pe.dirty)
        with closing(pdfium.PdfDocument(target)) as exported:
            self.assertEqual(len(exported), 3)
            for index, text in enumerate(("Viaje lunar", "Segundo viaje", "Segundo viaje")):
                with closing(exported[index]) as page:
                    self.assertTrue(find_on_page(page, text))
        self.assertEqual(self.source.read_bytes(), original)

    def test_discard_cancel_delete_and_safe_copy(self):
        pe = self.pe
        self.assertTrue(pe.open_document(self.source))
        with self.assertRaises(ValueError):
            save_copy(pe.doc, pe.path, self.source)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            pe.delete_page()
        self.assertEqual(len(pe.doc), 1)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel):
            pe.close_document()
            self.assertFalse(pe.open_document(self.source))
        self.assertTrue(pe.dirty)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Discard):
            pe.close_document()
        self.assertIsNone(pe.doc)
        with closing(pdfium.PdfDocument(self.source)) as original:
            self.assertEqual(len(original), 2)
