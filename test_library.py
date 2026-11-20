"""Library navigation and management using an isolated reading profile."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QEvent, QSettings, Qt
from PySide6.QtTest import QTest
from collection import FAVORITE
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QLineEdit,
    QMessageBox,
    QPushButton,
)

from reader import Reader


class LibraryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=temp.name))
        prefs = QSettings(str(self.root / "prefs.ini"), QSettings.IniFormat)
        self.enterContext(patch("collection.QSettings", return_value=prefs))
        self.window = Reader()
        self.addCleanup(self.window.close)

    def test_recursive_import_and_independent_favorites(self):
        root = self.root / "Serie"
        deepest = root / "Extras" / "Más"
        deepest.mkdir(parents=True)
        (root / "Vacía").mkdir()
        books = [root / "A.pdf", deepest.parent / "B.cbz", deepest / "C.cbr"]
        for path in [*books, deepest / "Notas.txt"]:
            path.touch()
        collection = self.window.collection
        tabs = self.window.tabs
        self.assertEqual(
            [tabs.tabText(i) for i in range(tabs.count())],
            ["Mi colección", "Favoritos", "Escenas y vistos"],
        )
        import_button = next(
            b for b in collection.findChildren(QPushButton) if b.text() == "Importar carpeta…"
        )
        with patch.object(QFileDialog, "getExistingDirectory", return_value=str(root)):
            import_button.click()
            import_button.click()
        self.assertEqual(collection.model.rowCount(), 3)
        self.assertIn("Serie/Vacía", collection.catalog.shelves())
        collection.group = "Serie/Extras/Más"
        collection.reload()
        self.assertEqual(collection.model.rowCount(), 1)
        collection.stack.currentWidget().selectAll()
        collection.fill_actions(collection.actions)
        next(a for a in collection.actions.actions() if a.text() == "Añadir a Favoritos").trigger()
        tabs.setCurrentWidget(self.window.favorites)
        self.assertEqual(self.window.favorites.model.item(0).data(), str(books[2]))
        tabs.setCurrentWidget(collection)
        self.assertEqual(collection.model.rowCount(), 3)

    def test_visual_states_and_compact_shelf(self):
        w = self.window
        book = self.root / "Libro.cbz"
        book.touch()
        w.catalog.add([book])
        w.collection.reload()
        w.show()
        w.resize(760, 440)
        self.app.processEvents()
        collection = w.collection
        collection.view.setCurrentIndex(2)
        self.app.processEvents()
        self.assertTrue(w.collection_header.compact)
        self.assertLessEqual(
            collection.icons.gridSize().height(), collection.icons.viewport().height()
        )
        self.assertFalse(collection.manage.isEnabled())
        collection.icons.selectAll()
        self.assertTrue(collection.manage.isEnabled())
        control = w.manga

        def appearance():
            return control.icon().pixmap(18, 18).toImage()

        QApplication.sendEvent(control, QEvent(QEvent.Leave))
        idle = appearance()
        QApplication.sendEvent(control, QEvent(QEvent.Enter))
        hover = appearance()
        control.setChecked(True)
        active = appearance()
        control.setEnabled(False)
        self.assertNotEqual(idle, hover)
        self.assertNotEqual(hover, active)
        self.assertNotEqual(active, appearance())

    def test_favorite_star_in_each_view(self):
        w = self.window
        books = [self.root / "A.cbz", self.root / "B.cbz"]
        for path in books:
            path.touch()
        w.catalog.add(books)
        w.collection.reload()
        w.show()
        c = w.collection
        for mode in range(5):
            with self.subTest(mode=mode):
                c.view.setCurrentIndex(mode)
                self.app.processEvents()
                view = c.stack.currentWidget()
                view.setCurrentIndex(c.model.index(1, 0))
                index = c.model.index(0, 0)
                delegate = view.itemDelegateForIndex(index)
                star = delegate.star_rect(view.visualRect(index)).center()
                self.assertEqual(view.indexAt(star), index)
                for expected in (True, False, True):
                    QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=star)
                    self.assertEqual(index.data(FAVORITE), expected)
                    self.assertEqual(c.selected(), [str(books[1])])
                    self.assertEqual(w.catalog.favorites(), [str(books[0])] if expected else [])
                    self.assertIsNone(w.book)
                    QTest.qWait(35)
                w.tabs.setCurrentWidget(w.favorites)
                fav = w.favorites
                fav.view.setCurrentIndex(mode)
                self.app.processEvents()
                fav_view = fav.stack.currentWidget()
                idx = fav.model.index(0, 0)
                star = (
                    fav_view.itemDelegateForIndex(idx).star_rect(fav_view.visualRect(idx)).center()
                )
                QTest.mouseClick(fav_view.viewport(), Qt.LeftButton, pos=star)
                self.assertEqual(fav.model.rowCount(), 1)
                QTest.qWait(310)
                self.assertEqual(fav.model.rowCount(), 0)
                self.assertIs(fav.stack.currentWidget(), fav.empty)
                w.tabs.setCurrentWidget(c)
                self.assertFalse(c.model.index(0, 0).data(FAVORITE))

    def test_manage_scenes_and_seen(self):
        w = self.window
        book = self.root / "A.cbz"
        book.touch()
        w.catalog.add([book])
        with w.db:
            w.db.executemany(
                "INSERT INTO bookmarks VALUES(?,?,?,?)",
                [(str(book), 1, "Inicio", ""), (str(book), 3, "Final", "Luna")],
            )
            w.db.execute("INSERT INTO recent VALUES(?,3,100)", (str(book),))
        w.home()
        w.tabs.setCurrentWidget(w.library)
        s = w.search
        self.assertEqual(s.list.topLevelItemCount(), 2)
        s.manage.click()
        s.query.setText("final")
        s.list.setCurrentItem(s.list.topLevelItem(0))

        def accept(dialog):
            title, labels = dialog.findChildren(QLineEdit)
            title.setText("Llegada")
            labels.setText("Viaje, Luna")
            return QDialog.Accepted

        with patch.object(QDialog, "exec", accept):
            s.edit.click()
        self.assertIsNone(w.book)
        self.assertEqual(
            w.db.execute("SELECT name,tags FROM bookmarks WHERE page=3").fetchone(),
            ("Llegada", "Viaje, Luna"),
        )
        s.query.clear()
        s.list.selectAll()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.No):
            s.delete.click()
        self.assertEqual(s.list.topLevelItemCount(), 2)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            s.delete.click()
        self.assertEqual(s.list.topLevelItemCount(), 0)
        w.seen.setCurrentItem(w.seen.topLevelItem(0))
        w.remove_seen.click()
        self.assertEqual(w.seen.topLevelItemCount(), 0)
        self.assertEqual(w.db.execute("SELECT page FROM recent").fetchone(), (3,))
        self.assertTrue(book.exists())
