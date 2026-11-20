"""Library navigation and management using an isolated reading profile."""

import io
import zipfile
import os
import sqlite3
from contextlib import closing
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
    QMenu,
    QFileDialog,
    QLineEdit,
    QMessageBox,
    QPushButton,
)

from reader import Reader, library_database
from PIL import Image
from library_backup import export_library, read_backup, match_locations, restore_library


class ProfileMigrationTests(unittest.TestCase):
    def test_migrate_committed_history_once(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, LOCALAPPDATA=temp):
            old = Path(temp) / "B-Reader" / "lecturas.sqlite3"
            old.parent.mkdir()
            with closing(sqlite3.connect(old)) as source:
                source.execute("PRAGMA journal_mode=WAL")
                source.execute("CREATE TABLE bookmarks(name TEXT)")
                source.execute("INSERT INTO bookmarks VALUES('Escena guardada')")
                source.commit()
                target = library_database()
                self.assertEqual(target.parent.name, "B-Library")
                with closing(sqlite3.connect(target)) as migrated:
                    self.assertEqual(
                        migrated.execute("SELECT name FROM bookmarks").fetchone(),
                        ("Escena guardada",),
                    )
                    migrated.execute("INSERT INTO bookmarks VALUES('Nueva escena')")
                    migrated.commit()
                with closing(sqlite3.connect(library_database())) as reopened:
                    self.assertEqual(
                        reopened.execute("SELECT COUNT(*) FROM bookmarks").fetchone(), (2,)
                    )
                self.assertEqual(source.execute("SELECT COUNT(*) FROM bookmarks").fetchone(), (1,))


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
        menu = QMenu()
        collection.fill_actions(menu, collection.selected())
        labels = [action.text() for action in menu.actions()]
        self.assertNotIn("Añadir a Favoritos", labels)
        self.assertNotIn("Quitar de Favoritos", labels)
        self.window.show()
        self.app.processEvents()
        view = collection.icons
        index = collection.model.index(0, 0)
        star = view.itemDelegateForIndex(index).star_rect(view.visualRect(index))
        QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=star.center())
        tabs.setCurrentWidget(self.window.favorites)
        self.assertEqual(self.window.favorites.model.item(0).data(), str(books[2]))
        tabs.setCurrentWidget(collection)
        self.assertEqual(collection.model.rowCount(), 3)

    def test_series_navigation_filters_and_relink(self):
        w = self.window
        c = w.collection
        shelf = w.catalog.add_shelf("", "Serie")
        w.catalog.set_series(shelf, True)
        image = io.BytesIO()
        Image.new("RGB", (10, 10)).save(image, format="PNG")
        books = [self.root / f"Cróssed {number}.cbz" for number in ("010", "002", "001")]
        for book in books:
            with zipfile.ZipFile(book, "w") as archive:
                for n in range(3):
                    archive.writestr(f"{n}.png", image.getvalue())
        w.catalog.add(books, shelf)
        w.catalog.set_favorite([books[1]], True)
        c.group = shelf
        c.reload()
        self.assertEqual(
            [c.model.item(i).data() for i in range(3)], list(map(str, reversed(books)))
        )
        c.title_query.setText("crossed 2")
        c.format_filter.setCurrentText("CBZ")
        c.only_favorites.setChecked(True)
        c.state_filter.setCurrentText("Sin empezar")
        self.assertEqual(c.model.rowCount(), 1)
        self.assertEqual(c.model.item(0).data(), str(books[1]))
        c.mark_state([str(books[1])], 1)
        self.assertEqual(c.model.rowCount(), 0)
        c.state_filter.setCurrentText("En lectura")
        self.assertEqual(c.model.rowCount(), 1)
        w.catalog.order_volumes(shelf, list(map(str, books)))
        w.open_book(str(books[0]))
        w.double.setChecked(True)
        w.go(1)
        self.assertEqual(w.following, str(books[1]))
        self.assertEqual(
            w.db.execute(
                "SELECT read_state FROM library_files WHERE path=?", (str(books[0]),)
            ).fetchone(),
            (2,),
        )
        w.next_tome.click()
        self.assertEqual(w.path, str(books[1]))
        w.go(1)
        w.home()
        with w.db:
            w.db.execute("INSERT INTO bookmarks VALUES(?,1,'Escena','Viaje')", (str(books[1]),))
        renamed = books[1].with_name("Libro renombrado.cbz")
        books[1].rename(renamed)
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(renamed), "")):
            w.open_book(str(books[1]))
        self.assertEqual(w.path, str(renamed))
        self.assertEqual(w.index, 1)
        self.assertEqual(w.catalog.favorites(), [str(renamed)])
        self.assertEqual(
            w.db.execute("SELECT path,name,tags FROM bookmarks").fetchone(),
            (str(renamed), "Escena", "Viaje"),
        )
        self.assertEqual(w.catalog.next_volume(books[0]), str(renamed))

    def test_portable_backup_and_atomic_restore(self):
        w = self.window
        shelf = w.catalog.add_shelf("", "Serie")
        w.catalog.set_series(shelf, True)
        first, second = [self.root / name for name in ("Tomo 2.cbz", "Especial.pdf")]
        for p in (first, second):
            p.touch()
        w.catalog.add([first, second], shelf)
        w.catalog.order_volumes(shelf, [str(second), str(first)])
        w.catalog.set_favorite([second], True)
        w.catalog.set_state([second], 2)
        with w.db:
            w.db.execute("INSERT INTO bookmarks VALUES(?,2,'Escena','Luna')", (str(second),))
            w.db.execute("INSERT INTO reading_modes VALUES(?,1,1)", (str(second),))
            w.db.execute("INSERT INTO recent VALUES(?,2,100)", (str(second),))
        copy = self.root / "Libros.blibrary"
        export_library(w.db, copy)
        other = self.root / "unidad"
        other.mkdir()
        moved = other / second.name
        second.rename(moved)
        first.rename(other / first.name)
        nested = other / "otra"
        nested.mkdir()
        (nested / first.name).touch()
        tables = read_backup(copy)
        mapping = match_locations(tables, other)
        self.assertEqual(mapping, {second: moved})
        w.catalog.forget([first, second])
        restore_library(w.db, tables, mapping)
        self.assertEqual(w.catalog.next_volume(moved), str(first))
        self.assertEqual(w.catalog.favorites(), [str(moved)])
        self.assertEqual(w.catalog.recents(), [(str(moved), 2)])
        self.assertEqual(
            w.db.execute(
                "SELECT read_state FROM library_files WHERE path=?", (str(moved),)
            ).fetchone(),
            (2,),
        )
        self.assertEqual(
            w.db.execute("SELECT path,manga,spread FROM reading_modes").fetchone(),
            (str(moved), 1, 1),
        )
        self.assertEqual(
            w.db.execute("SELECT path,name,tags FROM bookmarks").fetchone(),
            (str(moved), "Escena", "Luna"),
        )
        tables["bookmarks"] *= 2
        with self.assertRaises(sqlite3.IntegrityError):
            restore_library(w.db, tables, {})
        self.assertEqual(w.catalog.favorites(), [str(moved)])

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
        self.assertFalse(collection.selected())
        collection.icons.selectAll()
        self.assertTrue(collection.selected())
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

    def test_read_badge_in_each_view_and_filtered_favorites(self):
        w = self.window
        a, b = [self.root / name for name in ("A.cbz", "B.cbz")]
        for path in (a, b):
            path.touch()
        w.catalog.add([a, b])
        w.catalog.set_favorite([a], True)
        with w.db:
            w.db.execute("INSERT INTO recent VALUES(?,5,100)", (str(a),))
        w.catalog.set_state([a], 1)
        w.home()
        w.show()
        c = w.collection
        for mode in range(5):
            with self.subTest(mode=mode):
                c.view.setCurrentIndex(mode)
                self.app.processEvents()
                view = c.stack.currentWidget()
                idx = c.model.index(0, 0)
                view.setCurrentIndex(c.model.index(1, 0))
                delegate = view.itemDelegateForIndex(idx)
                rect = view.visualRect(idx)
                target = delegate.read_rect(rect)
                self.assertGreater(target.top(), delegate.star_rect(rect).bottom())
                self.assertTrue(rect.contains(target))
                for expected in (2, 0):
                    QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=target.center())
                    self.assertEqual(
                        w.db.execute(
                            "SELECT read_state FROM library_files WHERE path=?", (str(a),)
                        ).fetchone(),
                        (expected,),
                    )
                    self.assertEqual(delegate.is_read(idx), expected == 2)
                    self.assertEqual(c.selected(), [str(b)])
                    self.assertIsNone(w.book)
                    self.assertEqual(w.catalog.favorites(), [str(a)])
        self.assertEqual(w.catalog.recents(), [(str(a), 0)])
        w.tabs.setCurrentWidget(w.favorites)
        fav = w.favorites
        fav.state_filter.setCurrentText("Sin empezar")
        self.app.processEvents()
        idx = fav.model.index(0, 0)
        view = fav.stack.currentWidget()
        target = view.itemDelegateForIndex(idx).read_rect(view.visualRect(idx))
        QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=target.center())
        self.assertEqual(fav.model.rowCount(), 0)
        fav.state_filter.setCurrentText("Terminado")
        self.assertEqual(fav.model.item(0).data(), str(a))

    def trigger_popup(self, text):
        menu = self.app.activePopupWidget()
        self.assertIsInstance(menu, QMenu)
        action = next(a for a in menu.actions() if a.text() == text)
        menu.close()
        action.trigger()

    def test_context_menu_targets_and_cancel(self):
        w = self.window
        books = [self.root / f"{i}.cbz" for i in range(3)]
        for path in books:
            path.touch()
        w.catalog.add(books)
        w.home()
        w.show()
        c = w.collection
        c.view.setCurrentIndex(2)
        self.app.processEvents()
        c.icons.setCurrentIndex(c.model.index(0, 0))
        clicked = c.model.index(2, 0)
        where = c.icons.visualRect(clicked).center()

        dialogs = []

        def cancel(dialog):
            dialogs.append((dialog.detailedText(), dialog.defaultButton().text()))
            dialog.defaultButton().click()

        with patch.object(c, "move_to_trash") as move, patch.object(QMessageBox, "exec", cancel):
            c.file_menu(c.icons, where)
            self.trigger_popup("Borrar del dispositivo…")
        move.assert_not_called()
        self.assertEqual(dialogs, [(str(books[2]), "Cancelar")])
        self.assertEqual(len(w.catalog.files()), 3)

        with patch.object(c, "confirm_removal", return_value=True):
            c.file_menu(c.icons, where)
            self.trigger_popup("Dejar de gestionar…")
        self.assertTrue(books[2].is_file())
        self.assertEqual({p for p, _ in w.catalog.files()}, set(map(str, books[:2])))

    def test_partial_recycling_keeps_failed_entry(self):
        w = self.window
        paths = [self.root / f"{i}.pdf" for i in range(2)]
        for path in paths:
            path.touch()
        w.catalog.add(paths)
        w.catalog.set_favorite(paths, True)
        with w.db:
            for path in paths:
                w.db.execute("INSERT INTO recent VALUES(?,2,100)", (str(path),))
                w.db.execute("INSERT INTO bookmarks VALUES(?,2,'Escena','')", (str(path),))

        def simulated_recycle(path):
            if path == paths[1]:
                raise OSError("La unidad rechazó el envío")
            path.rename(self.root / "recycled.pdf")

        c = w.collection
        with patch.object(c, "confirm_removal", return_value=True), patch.object(
            c, "move_to_trash", side_effect=simulated_recycle
        ), patch.object(QMessageBox, "warning") as warning:
            c.trash_files(list(map(str, paths)))
        warning.assert_called_once()
        self.assertEqual(w.catalog.favorites(), [str(paths[1])])
        self.assertEqual(w.catalog.recents(), [(str(paths[1]), 2)])
        self.assertEqual(w.search.list.topLevelItemCount(), 1)
        self.assertTrue(paths[1].is_file())
        self.assertFalse(paths[0].exists())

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
        w.show()
        self.app.processEvents()
        w.seen.setCurrentItem(w.seen.topLevelItem(0))
        w.seen_menu(w.seen.visualItemRect(w.seen.currentItem()).center())
        self.trigger_popup("Quitar de vistos")
        self.assertEqual(w.seen.topLevelItemCount(), 0)
        self.assertEqual(w.db.execute("SELECT page FROM recent").fetchone(), (3,))
        self.assertTrue(book.exists())
