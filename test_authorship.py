import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QObject, QPoint, QSettings, Qt, QUrl, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

from authorship import CreditError, verify_credit_label
from reader import Reader


class CapturedLink(QObject):
    @Slot(QUrl)
    def capture(self, url):
        self.url = url.toString()


class AuthorshipTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=temp.name))
        settings = QSettings(str(Path(temp.name) / "test.ini"), QSettings.IniFormat)
        self.enterContext(patch("collection.QSettings", return_value=settings))

    def test_clicking_highlighted_name_opens_exact_profile(self):
        reader = Reader()
        self.addCleanup(reader.close)
        reader.show()
        self.app.processEvents()
        credit = reader.bar.findChild(QLabel, "authorCredit")
        receiver = CapturedLink()
        QDesktopServices.setUrlHandler("https", receiver, "capture")
        self.addCleanup(QDesktopServices.unsetUrlHandler, "https")
        point = QPoint(credit.fontMetrics().horizontalAdvance("Por BEA"), credit.height() // 2)
        QTest.mouseClick(credit, Qt.LeftButton, pos=point)
        self.assertEqual(receiver.url, "https://github.com/BeatNiz")

    def test_altered_credit_stops_startup_before_opening_library(self):
        def remove_or_edit(toolbar):
            credit = toolbar.findChild(QLabel, "authorCredit")
            change(credit)
            verify_credit_label(toolbar)

        changes = (
            lambda w: w.setParent(None),
            lambda w: w.hide(),
            lambda w: w.setText(w.text().replace("BEATNIZ", "Otro")),
            lambda w: w.setText(w.text().replace("github.com/BeatNiz", "example.org")),
            lambda w: w.setOpenExternalLinks(False),
        )
        for change in changes:
            with self.subTest(change=change), patch("reader.verify_credit_label", remove_or_edit), \
                    patch("reader.library_database") as database:
                with self.assertRaises(CreditError):
                    Reader()
                database.assert_not_called()
