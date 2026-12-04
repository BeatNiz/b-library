import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

import file_associations as associations
from catalog import FORMATS
from reader import Reader


class StartupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(temp)
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=temp))
        self.settings = QSettings(str(self.root / "prefs.ini"), QSettings.IniFormat)
        self.enterContext(patch("collection.QSettings", return_value=self.settings))

    def test_document_opens_in_reader_and_library_can_reopen_it(self):
        path = self.root / "Capítulo uno.TXT"
        path.write_text("Primera página", encoding="utf-8")
        reader = Reader(str(path))
        self.addCleanup(reader.close)
        self.assertIs(reader.stack.currentWidget(), reader.reading)
        self.assertEqual(Path(reader.path), path)
        self.assertFalse(reader.collection.shelf_nodes)
        reader.home_button.click()
        self.assertIs(reader.stack.currentWidget(), reader.tabs)
        self.assertTrue(reader.collection.shelf_nodes)
        reader.collection.opened.emit(str(path))
        self.assertIs(reader.stack.currentWidget(), reader.reading)

    def test_no_document_and_missing_document_open_collection(self):
        for path in (None, str(self.root / "missing.cbz")):
            with self.subTest(path=path), patch("reader.QMessageBox.warning") as warning:
                reader = Reader(path)
                try:
                    self.assertIs(reader.stack.currentWidget(), reader.tabs)
                    self.assertIs(reader.tabs.currentWidget(), reader.collection)
                    self.assertTrue(reader.collection.shelf_nodes)
                    self.assertEqual(warning.called, bool(path))
                finally:
                    reader.close()


@unittest.skipUnless(sys.platform == "win32", "Windows file associations")
class AssociationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.values = {}
        self.enterContext(patch.object(associations, "read_value",
                                      side_effect=lambda k, n: self.values.get((k, n))))
        self.enterContext(patch.object(associations, "write_value",
                                      side_effect=lambda k, n, v: self.values.update({(k, n): v})))
        self.enterContext(patch.object(associations, "discard_value",
                                      side_effect=lambda k, n: self.values.pop((k, n), None)))
        self.enterContext(patch("file_associations.ctypes.windll.shell32.SHChangeNotify"))
        self.defaults = self.enterContext(patch.object(associations, "open_defaults"))

    def test_picker_registers_only_selected_formats_and_preserves_other_apps(self):
        other = (r"Software\Classes\.pdf\OpenWithProgids", "OtherPDF")
        self.values[other] = b""
        dialog = associations.AssociationDialog(None, True)
        self.assertEqual(set(dialog.boxes), FORMATS)
        for ext in (".cbz", ".pdf"):
            dialog.boxes[ext].setChecked(True)
        dialog.accept()
        self.defaults.assert_called_once_with({".pdf", ".cbz"})
        self.assertEqual(associations.registered_formats(), {".cbz", ".pdf"})
        dlg = associations.AssociationDialog(None, False)
        for ext, box in dlg.boxes.items():
            self.assertEqual(box.isChecked(), ext in {".cbz", ".pdf"})
        dlg.boxes[".pdf"].setChecked(False)
        dlg.accept()
        self.assertEqual(associations.registered_formats(), {".cbz"})
        self.assertIn(other, self.values)
        self.assertFalse(any("UserChoice" in k for k, n in self.values))
        self.assertTrue(self.values[(r"Software\Classes\BeatNiz.BLibrary.Astro.Comic\shell\open\command", "")].endswith(' "%1"'))

    def test_skip_remembers_this_location_and_can_reopen_from_settings(self):
        with patch.object(associations.AssociationDialog, "exec", return_value=0) as wizard:
            associations.configure_associations(None, first_run=True)
            associations.configure_associations(None, first_run=True)
            wizard.assert_called_once()
            self.assertEqual(associations.registered_formats(), set())
            self.defaults.assert_not_called()
            associations.configure_associations(None)
            self.assertEqual(wizard.call_count, 2)
            with patch.object(associations, "open_command", return_value='different location'):
                associations.configure_associations(None, first_run=True)
            self.assertEqual(wizard.call_count, 3)
