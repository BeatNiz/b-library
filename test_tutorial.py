import io
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from folder_settings import SettingsDialog
from guided_tour import SEEN_KEY
from reader import Reader


class TutorialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=temp.name))
        self.settings = QSettings(str(self.root / "guide.ini"), QSettings.IniFormat)
        self.enterContext(patch("collection.QSettings", return_value=self.settings))

    def window(self):
        reader = Reader()
        self.addCleanup(reader.close)
        reader.show()
        self.app.processEvents()
        return reader

    def test_first_launch_omit_and_replay_from_settings(self):
        reader = self.window()
        reader.offer_tutorial()
        self.assertTrue(reader.tour.isVisible())
        self.assertEqual(reader.db.execute("SELECT value FROM library_options WHERE key=?", (SEEN_KEY,)).fetchone(), ("1",))
        QTest.keyClick(reader.tour.forward, Qt.Key_Escape)
        self.assertIsNone(reader.tour)
        second = self.window()
        second.offer_tutorial()
        self.assertIsNone(second.tour)

        def replay(dialog):
            dialog.replay.click()
            return dialog.result()

        with patch.object(SettingsDialog, "exec", replay):
            second.settings_button.click()
        self.assertEqual(second.tour.index, 0)
        self.assertTrue(second.tour.isVisible())

    def test_tour_navigates_actual_controls_and_restores_tab(self):
        reader = self.window()
        reader.offer_tutorial()
        reader.tour.skip.click()
        reader.select_converter()
        reader.resize(760, 440)
        reader.start_tutorial()
        tour = reader.tour
        self.app.processEvents()
        self.assertFalse(tour.back.isEnabled())
        QTest.mouseClick(tour, Qt.LeftButton, pos=tour.highlight.center())
        self.assertEqual(tour.index, 1)
        QTest.keyClick(tour.forward, Qt.Key_Left)
        self.assertEqual(tour.index, 0)
        for i, (tab, anchor, _, _) in enumerate(tour.steps):
            self.app.processEvents()
            self.assertEqual(tour.index, i)
            self.assertTrue(anchor.isVisible(), tour.title.text())
            self.assertIs(reader.tabs.currentWidget(), tab)
            self.assertTrue(tour.rect().contains(tour.card.geometry()))
            self.assertFalse(tour.highlight.isEmpty())
            if i == 3:
                reader.resize(1100, 780)
            tour.forward.click()
        self.assertIsNone(reader.tour)
        self.assertIs(reader.tabs.currentWidget(), reader.converter)
        reader.offer_tutorial()
        self.assertIsNone(reader.tour)

    def test_first_launch_with_book_stays_on_saved_page(self):
        reader = self.window()
        path = self.root / "Manga.cbz"
        with io.BytesIO() as page:
            Image.new("RGB", (40, 60), "white").save(page, "PNG")
            with zipfile.ZipFile(path, "w") as book:
                for i in range(3):
                    book.writestr(f"{i}.png", page.getvalue())
        reader.open_book(path, 1)
        book = reader.book
        reader.offer_tutorial()
        tour = reader.tour
        self.assertIs(tour.anchor, reader.tb)
        with patch.object(reader, "horizontal") as turn:
            for _ in tour.steps:
                QTest.keyClick(tour.forward, Qt.Key_Right)
            turn.assert_not_called()
        self.assertIsNone(reader.tour)
        self.assertIs(reader.book, book)
        self.assertEqual(reader.index, 1)
