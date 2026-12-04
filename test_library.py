"""Library navigation and management using an isolated reading profile."""

import io
import json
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
from bibliography_dialog import BibliographyDialog
from catalog import completion_text
from folder_settings import SettingsDialog, includes_contents
from collection import DETAIL_COLUMNS, FAVORITE, Collection
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QMenu,
    QFileDialog,
    QLineEdit,
    QMessageBox,
    QPushButton,
)

from reader import Reader, library_database
from PIL import Image
from listing_export import (
    LIST_FIELDS,
    ListingDialog,
    collection_records,
    listing_lines,
    save_listing,
)
from library_backup import export_library, read_backup, match_locations, restore_library


class ProfileMigrationTests(unittest.TestCase):
    def test_portable_profile_survives_copy_and_rebases_only_internal_books(self):
        from catalog import Catalog
        from portable_profile import relocate_catalog

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            first = base / "Portátil"
            moved = base / "Otra unidad" / "Colección"
            external = base / "Portátil externo" / "Ajeno.pdf"
            local_book = first / "Libros" / "Número 1.cbz"
            new_book = moved / "Libros" / local_book.name
            local_db = base / "perfil" / "B-Library" / "lecturas.sqlite3"
            local_db.parent.mkdir(parents=True)
            with closing(sqlite3.connect(local_db)) as installed:
                installed.execute("CREATE TABLE recent(path TEXT PRIMARY KEY,page INTEGER,used INTEGER)")
                installed.executemany("INSERT INTO recent VALUES(?,3,1)",
                                      [(str(local_book),), (str(external),)])
                installed.commit()
            prefs = QSettings(str(base / "local.ini"), QSettings.IniFormat)
            prefs.setValue("catalog/view", "Detalles")
            make_settings = QSettings
            def settings(store, app):
                return prefs if store == "BeatNiz" else make_settings(store, app)
            with (patch.dict(os.environ, LOCALAPPDATA=str(local_db.parents[1])),
                  patch("portable_profile.portable_root", return_value=first),
                  patch("portable_profile.QSettings", wraps=QSettings) as factory):
                factory.side_effect = settings
                factory.IniFormat, factory.NoError = QSettings.IniFormat, QSettings.NoError
                dbfile = library_database()
            self.assertEqual(dbfile, first / "Datos" / local_db.name)
            ini = QSettings(str(dbfile.with_name("ajustes.ini")), QSettings.IniFormat)
            self.assertEqual(ini.value("catalog/view"), "Detalles")
            del ini
            with closing(sqlite3.connect(dbfile)) as db:
                db.execute("CREATE TABLE bookmarks(path TEXT,page INTEGER,name TEXT,tags TEXT,PRIMARY KEY(path,page))")
                db.execute("CREATE TABLE reading_modes(path TEXT PRIMARY KEY,manga INTEGER,spread INTEGER)")
                db.execute("INSERT INTO bookmarks VALUES(?,3,'Escena','Luna')", (str(local_book),))
                db.execute("INSERT INTO reading_modes VALUES(?,1,1)", (str(local_book),))
                db.commit()
                Catalog(db, portable_root=first).set_favorite([local_book], True)
            moved.parent.mkdir()
            first.rename(moved)
            with (patch("portable_profile.portable_root", return_value=moved),
                  patch("portable_profile.QSettings", side_effect=AssertionError("leyó el registro")),
                  closing(sqlite3.connect(library_database())) as db):
                Catalog(db, portable_root=moved)
                self.assertEqual(db.execute("SELECT path FROM library_files WHERE favorite=1").fetchone(), (str(new_book),))
                self.assertEqual(db.execute("SELECT path,name,tags FROM bookmarks").fetchone(), (str(new_book),"Escena","Luna"))
                self.assertEqual(db.execute("SELECT * FROM reading_modes").fetchone(), (str(new_book),1,1))
                self.assertEqual(set(db.execute("SELECT path,page FROM recent")), {(str(new_book),3),(str(external),3)})
                with db:
                    relocate_catalog(db, moved)
            with closing(sqlite3.connect(local_db)) as original:
                self.assertIn((str(local_book),), original.execute("SELECT path FROM recent"))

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

    def test_smart_collection_tracks_books_across_shelves_and_backups(self):
        from smart_collections import SmartCollectionDialog

        w = self.window
        panel = w.collection
        first, other, new = (self.root / f"Serie {i}.cbz" for i in (1, 2, 3))
        for path, kind in ((first, "Manga"), (other, "Libro")):
            path.touch()
            w.catalog.add([path], w.catalog.add_shelf("", path.stem))
            fields, _, page = w.catalog.bibliography(path)
            fields["work_type"] = kind
            w.catalog.save_bibliography(path, fields, 0, page)

        def save(dialog):
            dialog.name.setText("Manga pendiente")
            dialog.kind.setCurrentText("Manga")
            dialog.state.setCurrentText("Sin empezar")
            return QDialog.Accepted

        panel.title_query.setText("serie")
        with patch.object(SmartCollectionDialog, "exec", save):
            panel.edit_smart("")
        self.assertEqual(panel.heading.text(), "Manga pendiente")
        self.assertEqual(panel.title_query.text(), "")
        self.assertEqual(panel.model.item(0).data(), str(first))
        self.assertEqual(panel.model.rowCount(), 1)
        self.assertEqual(panel.smart_rules[panel.smart_name].query, "serie")
        panel.toggle_read(panel.model.index(0, 0))
        self.assertEqual(panel.model.rowCount(), 0)
        new.touch()
        w.catalog.add([new])
        fields, _, page = w.catalog.bibliography(new)
        fields["work_type"] = "Manga"
        w.catalog.save_bibliography(new, fields, 0, page)
        panel.reload()
        self.assertEqual(panel.model.item(0).data(), str(new))
        panel.tree.setCurrentItem(panel.shelf_nodes[""])
        self.assertEqual(panel.model.rowCount(), 3)
        panel.smart_picker.setCurrentIndex(1)
        self.assertEqual(panel.model.rowCount(), 1)

        def rename(dialog):
            dialog.name.setText("Mangas terminados")
            dialog.state.setCurrentText("Terminado")
            return QDialog.Accepted

        with patch.object(SmartCollectionDialog, "exec", rename):
            panel.edit_smart(panel.smart_name)
        self.assertEqual(panel.model.item(0).data(), str(first))
        backup = self.root / "inteligentes.blibrary"
        export_library(w.db, backup)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            panel.delete_smart()
        self.assertEqual(panel.model.rowCount(), 3)
        self.assertEqual(panel.smart_picker.count(), 1)
        restore_library(w.db, read_backup(backup), {})
        panel.reload()
        panel.smart_picker.setCurrentIndex(1)
        self.assertEqual(panel.smart_name, "Mangas terminados")
        self.assertEqual(panel.model.item(0).data(), str(first))
        legacy = json.loads(backup.read_text("utf8"))
        legacy["version"] = 4
        del legacy["tables"]["smart_collections"]
        backup.write_text(json.dumps(legacy), "utf8")
        self.assertEqual(read_backup(backup)["smart_collections"], [])

    def test_embedded_cards_and_smart_filters(self):
        w = self.window
        comic = self.root / "uno.cbz"
        with zipfile.ZipFile(comic, "w") as z:
            z.writestr("ComicInfo.xml", "<ComicInfo><Title>Original</Title><Series>Órbita</Series>"
                       "<Writer>María Sol</Writer><Publisher>Norte</Publisher><Year>2021</Year></ComicInfo>")
        epub = self.root / "dos.epub"
        with zipfile.ZipFile(epub, "w") as z:
            z.writestr("META-INF/container.xml", '<container><rootfile full-path="book.opf"/></container>')
            z.writestr("book.opf", '<package><metadata><title>Libro</title><creator>Ana</creator>'
                       '<meta name="calibre:series" content="Sur"/></metadata></package>')
        fb2 = self.root / "tres.fb2"
        fb2.write_text('<FictionBook><description><title-info><book-title>Viaje</book-title>'
                       '<author><first-name>Juan</first-name><last-name>Mar</last-name></author>'
                       '</title-info><publish-info><publisher>Sur</publisher></publish-info>'
                       '</description><body/></FictionBook>', encoding="utf8")
        w.catalog.scan_folders([self.root], "Libros")
        fields, state, page = w.catalog.bibliography(comic)
        self.assertEqual(fields["publication_date"], "2021")
        self.assertEqual(w.catalog.bibliography(epub)[0]["series_title"], "Sur")
        self.assertEqual(w.catalog.bibliography(fb2)[0]["authors"], "Juan Mar")
        fields.update(title="Mi título", publication_date="")
        w.catalog.save_bibliography(comic, fields, state, page)
        w.catalog.add([comic])
        self.assertEqual(w.catalog.bibliography(comic)[0], fields)
        with w.db:
            w.db.execute("INSERT INTO smart_collections VALUES(?,?,?,?,?,?,?,?,?)",
                         ("Elegidos", "", "", "", -1, 0, "orbita", "maria", "nor"))
        panel = w.collection
        panel.open_smart("Elegidos")
        self.assertEqual(panel.model.rowCount(), 1)
        self.assertEqual(panel.model.item(0).text(), "Mi título")

    def test_review_metadata_only_applies_selected_fields_on_save(self):
        from PySide6.QtWidgets import QTableWidget

        path = self.root / "serie.cbz"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("ComicInfo.xml", "<ComicInfo><Title>Original</Title><Writer>Sol</Writer></ComicInfo>")
        catalog = self.window.catalog
        catalog.add([path])
        fields, state, page = catalog.bibliography(path)
        fields.update(title="Personal", authors="")
        catalog.save_bibliography(path, fields, state, page)
        editor = BibliographyDialog(catalog, path)
        editor.inputs["title"].setText("En edición")

        def compare(dialog):
            table = dialog.findChild(QTableWidget)
            rows = {table.item(i, 2).text(): i for i in range(table.rowCount())}
            self.assertEqual(table.item(rows["Original"], 1).text(), "En edición")
            self.assertEqual(table.item(rows["Original"], 0).checkState(), Qt.Unchecked)
            self.assertEqual(table.item(rows["Sol"], 0).checkState(), Qt.Checked)
            return QDialog.Accepted

        with patch.object(QDialog, "exec", compare):
            editor.review_metadata()
        self.assertEqual(editor.form_fields()["title"], "En edición")
        self.assertEqual(editor.form_fields()["authors"], "Sol")
        self.assertEqual(catalog.bibliography(path)[0], fields)
        editor.accept()
        self.assertEqual(catalog.bibliography(path)[0]["authors"], "Sol")

    def test_partial_legacy_card_and_v5_saved_filter_migrate(self):
        w = self.window
        comic = self.root / "antiguo.cbz"
        with zipfile.ZipFile(comic, "w") as z:
            z.writestr("ComicInfo.xml", "<ComicInfo><Title>Original</Title><Writer>Sol</Writer></ComicInfo>")
        with w.db:
            w.db.execute("INSERT INTO library_files(path,shelf,title) VALUES(?,?,?)",
                         (str(comic), "", "Mi edición"))
        w.catalog.add([comic])
        record = w.catalog.bibliography(comic)[0]
        self.assertEqual((record["title"], record["authors"]), ("Mi edición", "Sol"))
        path = self.root / "anterior.blibrary"
        export_library(w.db, path)
        data = json.loads(path.read_text("utf8"))
        data.update(version=5)
        data["tables"]["smart_collections"] = [["Pendientes", "", "", "", 0, 0]]
        path.write_text(json.dumps(data), "utf8")
        restore_library(w.db, read_backup(path), {})
        w.collection.open_smart("Pendientes")
        self.assertEqual(w.collection.model.item(0).text(), "Mi edición")

    def test_folder_expansion_survives_reload_and_restart(self):
        panel = self.window.collection
        catalog = panel.catalog
        parent = catalog.add_shelf("", "Serie")
        branch = catalog.add_shelf(parent, "Extras")
        catalog.add_shelf(branch, "Bocetos")
        other = catalog.add_shelf("", "Manga")
        catalog.add_shelf(other, "Tomo")
        panel.reload()
        self.assertTrue(panel.shelf_nodes[""].isExpanded())
        self.assertFalse(panel.shelf_nodes[parent].isExpanded())
        self.assertFalse(panel.shelf_nodes[other].isExpanded())

        panel.shelf_nodes[parent].setExpanded(True)
        panel.shelf_nodes[branch].setExpanded(True)
        panel.shelf_nodes[parent].setExpanded(False)
        panel.shelf_nodes[other].setExpanded(True)
        panel.reload()
        self.assertFalse(panel.shelf_nodes[parent].isExpanded())
        self.assertTrue(panel.shelf_nodes[other].isExpanded())
        panel.settings.sync()

        saved = QSettings(panel.settings.fileName(), QSettings.IniFormat)
        with patch("collection.QSettings", return_value=saved):
            reopened = Collection(catalog)
        self.addCleanup(reopened.close)
        self.assertFalse(reopened.shelf_nodes[parent].isExpanded())
        self.assertTrue(reopened.shelf_nodes[other].isExpanded())
        reopened.shelf_nodes[parent].setExpanded(True)
        self.assertTrue(reopened.shelf_nodes[branch].isExpanded())

    def test_collection_loads_cover_from_worker_and_reuses_disk_cache(self):
        from cover_worker import cached_cover

        panel = self.window.collection
        book = self.root / "Portada.cbz"
        image = io.BytesIO()
        Image.new("RGB", (120, 180), "red").save(image, "JPEG")
        with zipfile.ZipFile(book, "w") as archive:
            archive.writestr("01.jpg", image.getvalue())
        panel.catalog.add([book])
        panel.reload()
        self.window.show()
        from collection import COVER_READY

        for _ in range(100):
            if panel.model.item(0).data(COVER_READY):
                break
            QTest.qWait(50)
        self.assertTrue(panel.model.item(0).data(COVER_READY))
        cache = book.parent / "B-Library" / "portadas.sqlite3"
        with closing(sqlite3.connect(cache)) as db:
            with patch("cover_worker.render_cover", side_effect=AssertionError("render redundante")):
                self.assertTrue(cached_cover(db, book))
            with book.open("ab") as stream:
                stream.write(b"revision")
            with patch("cover_worker.render_cover", return_value=b"new") as render:
                self.assertEqual(cached_cover(db, book), b"new")
            render.assert_called_once_with(book, None)

    def test_scene_preview_uses_bookmarked_page_and_opens_it(self):
        w = self.window
        path = self.root / "Escenas.cbz"
        with zipfile.ZipFile(path, "w") as archive:
            for i, color in enumerate(("red", "blue")):
                image = io.BytesIO()
                Image.new("RGB", (100, 180), color).save(image, "PNG")
                archive.writestr(f"{i}.png", image.getvalue())
        w.catalog.add([path])
        with w.db:
            w.db.execute("INSERT INTO bookmarks VALUES(?,1,'Azul','color')", (str(path),))
        w.home()
        w.show()
        w.tabs.setCurrentWidget(w.library)
        w.search.query.setText("Azul")
        item = w.search.list.topLevelItem(0)
        for _ in range(160):
            if item.data(0, Qt.UserRole + 1):
                break
            QTest.qWait(50)
        self.assertTrue(item.data(0, Qt.UserRole + 1))
        image = item.icon(0).pixmap(72, 48).toImage()
        self.assertGreater(image.pixelColor(image.width() // 2, image.height() // 2).blue(), 240)
        QTest.mouseClick(w.search.list.viewport(), Qt.LeftButton,
                         pos=w.search.list.visualItemRect(item).center())
        self.assertEqual(w.path, str(path))
        self.assertEqual(w.index, 1)

    def test_open_folder_starts_at_first_title_in_every_view(self):
        w = self.window
        panel = w.collection
        folders = [w.catalog.add_shelf("", name) for name in ("Primera", "Segunda")]
        for folder in folders:
            books = [self.root / f"{folder}-{i:03}.cbz" for i in range(80)]
            for book in books:
                book.touch()
            w.catalog.add(books, folder)
        w.home()
        w.show()
        for mode in range(panel.view.count()):
            with self.subTest(mode=panel.view.itemText(mode)):
                panel.view.setCurrentIndex(mode)
                panel.tree.setCurrentItem(panel.shelf_nodes[folders[0]])
                self.app.processEvents()
                view = panel.stack.currentWidget()
                view.scrollToBottom()
                bar = view.verticalScrollBar()
                self.assertGreater(bar.value(), bar.minimum())
                item = panel.shelf_nodes[folders[1]]
                QTest.mouseClick(panel.tree.viewport(), Qt.LeftButton,
                                 pos=panel.tree.visualItemRect(item).center())
                self.app.processEvents()
                self.assertEqual(panel.group, folders[1])
                self.assertEqual(bar.value(), bar.minimum())
                self.assertTrue(view.visualRect(panel.model.index(0, 0)).intersects(view.viewport().rect()))

    def test_batch_marks_across_views_filters_and_favorites(self):
        collection = self.window.collection
        paths = [self.root / name for name in ("A.pdf", "B.pdf", "C.cbz")]
        for path in paths:
            path.touch()
        self.window.catalog.add(paths)
        collection.reload()
        self.window.show()
        self.app.processEvents()
        collection.multi_select.click()
        view = collection.icons
        for row in (0, 1, 0, 0):
            idx = collection.model.index(row, 0)
            view.scrollTo(idx)
            self.app.processEvents()
            # Even a click on a star selects the title while in selection mode.
            target = view.itemDelegateForIndex(idx).star_rect(view.visualRect(idx)).center()
            QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=target)
        self.assertEqual(set(collection.selected()), {str(p) for p in paths[:2]})
        self.assertEqual(self.window.catalog.favorites(), [])
        for index in (1, 0, 3, 4, 2):
            collection.view.setCurrentIndex(index)
            self.assertEqual(len(collection.selected()), 2)

        def mark(panel, label):
            next(a for a in panel.batch_mark.menu().actions() if a.text() == label).trigger()

        mark(collection, "Añadir a Favoritos")
        mark(collection, "Leído / terminado")
        stamps = dict(self.window.db.execute("SELECT path,completed_at FROM library_files"))
        self.assertTrue(all(stamps[str(path)] for path in paths[:2]))
        self.assertIsNone(stamps[str(paths[2])])
        self.assertEqual(set(self.window.catalog.favorites()), set(map(str, paths[:2])))
        collection.state_filter.setCurrentText("Terminado")
        collection.select_all.click()
        self.assertEqual(len(collection.selected()), 2)
        mark(collection, "En lectura")
        self.assertEqual(collection.model.rowCount(), 0)
        self.assertFalse(collection.batch_mark.isEnabled())
        self.assertFalse(self.window.db.execute(
            "SELECT 1 FROM library_files WHERE completed_at IS NOT NULL"
        ).fetchone())
        fav = self.window.favorites
        self.window.tabs.setCurrentWidget(fav)
        fav.multi_select.click()
        fav.select_all.click()
        mark(fav, "Quitar de Favoritos")
        self.assertEqual(fav.selected(), [])
        self.assertEqual(self.window.catalog.favorites(), [])
        fav.multi_select.click()
        self.assertFalse(fav.multi_select.isChecked())
        self.assertFalse(fav.batch_mark.isVisible())

    def test_bulk_marks_with_keyboard_selection_and_filtered_select_all(self):
        c = self.window.collection
        paths = [self.root / name for name in ("A.pdf", "B.cbz", "C.pdf")]
        for path in paths:
            path.touch()
        self.window.catalog.add(paths)
        c.reload()
        c.view.setCurrentIndex(1)
        self.window.show()
        self.app.processEvents()

        def click(row, modifier=Qt.NoModifier):
            idx = c.model.index(row, 0)
            QTest.mouseClick(c.details.viewport(), Qt.LeftButton, modifier,
                             c.details.visualRect(idx).center())

        click(0)
        click(2, Qt.ControlModifier)
        self.assertEqual(set(c.selected()), {str(paths[0]), str(paths[2])})
        self.assertTrue(c.batch_mark.isVisible())
        click(0)
        click(2, Qt.ShiftModifier)
        self.assertEqual(len(c.selected()), 3)
        c.format_filter.setCurrentText("PDF")
        c.multi_select.click()
        c.select_all.click()
        self.assertEqual(len(c.selected()), 2)
        c.select_all.click()
        self.assertEqual(c.selected(), [])
        c.select_all.click()
        next(a for a in c.batch_mark.menu().actions() if a.text() == "Leído / terminado").trigger()
        self.assertEqual([self.window.catalog.bibliography(p)[1] for p in paths], [2, 0, 2])

    def test_gallery_management_targets_only_selected_files(self):
        c = self.window.collection
        paths = [self.root / name for name in ("A.pdf", "B.pdf", "C.cbz")]
        for path in paths:
            path.touch()
        self.window.catalog.add(paths)
        self.window.catalog.add_shelf("", "Serie")
        self.window.show()
        c.reload()
        c.format_filter.setCurrentText("PDF")
        c.multi_select.click()
        c.select_all.click()
        expected = set(map(str, paths[:2]))

        def manage(label):
            menu = c.batch_manage.menu()
            menu.aboutToShow.emit()
            next(a for a in menu.actions() if a.text() == label).trigger()

        with patch.object(c, "centralize") as move:
            manage("Mover en el dispositivo…")
            self.assertEqual(set(move.call_args.kwargs["paths"]), expected)
        with patch("collection.QInputDialog.getItem", return_value=("/Serie", True)):
            manage("Agrupar en…")
        self.assertEqual(c.group, "Serie")
        self.assertEqual({path for path, shelf in self.window.catalog.files() if shelf == "Serie"}, expected)
        c.select_all.click()

        def cancel(dialog):
            self.assertEqual(set(dialog.detailedText().splitlines()), expected)
            self.assertIn("2 archivos", dialog.text())
            self.assertEqual(dialog.defaultButton().text(), "Cancelar")
            dialog.defaultButton().click()

        with patch.object(QMessageBox, "exec", cancel), patch.object(c, "move_to_trash") as trash:
            manage("Borrar del dispositivo…")
            trash.assert_not_called()
            manage("Dejar de gestionar…")
        self.assertEqual(set(c.selected()), expected)
        with patch.object(c, "confirm_removal", return_value=True) as confirm:
            manage("Dejar de gestionar…")
        self.assertEqual(set(confirm.call_args.args[0]), expected)
        self.assertEqual(confirm.call_args.kwargs, {"recycle": False})
        self.assertEqual([path for path, _ in self.window.catalog.files()], [str(paths[2])])
        self.assertTrue(all(path.exists() for path in paths))

    def test_extract_archive_from_context_menu_and_add_results(self):
        panel = self.window.collection
        source = self.root / "Serie"
        source.mkdir()
        package = source / "Paquete.zip"
        with zipfile.ZipFile(package, "w") as archive:
            archive.writestr("Álbum.cbr", b"comic")
            archive.writestr("Extras/Notas.txt", b"notas")
        with patch.object(QFileDialog, "getExistingDirectory", return_value=str(source)):
            panel.import_folder()
        panel.tree.setCurrentItem(panel.shelf_nodes["Serie"])
        self.assertEqual(panel.model.item(0).data(), str(package))
        menu = QMenu()
        panel.fill_actions(menu, [str(package)])
        action = next(action for action in menu.actions() if action.text() == "Extraer contenido…")
        with patch.object(QFileDialog, "getExistingDirectory", return_value=str(source)):
            action.trigger()
        output = source / "Paquete"
        comic = output / "Álbum.cbr"
        self.assertEqual(comic.read_bytes(), b"comic")
        self.assertEqual((output / "Extras/Notas.txt").read_bytes(), b"notas")
        self.assertEqual(dict(panel.catalog.files())[str(comic)], "Serie")
        self.assertEqual(panel.model.rowCount(), 2)
        self.assertTrue(package.is_file())

    def test_refresh_imported_folder_with_zip_by_button_and_f5(self):
        panel = self.window.collection
        root = self.root / "Serie"
        empty = root / "Extras"
        empty.mkdir(parents=True)
        (empty / "Paquete.zip").touch()
        with patch.object(QFileDialog, "getExistingDirectory", return_value=str(root)):
            panel.import_folder()
        shelf = "Serie/Extras"
        self.assertEqual(panel.catalog.folder_sources(shelf), [empty])
        panel.tree.setCurrentItem(panel.shelf_nodes[shelf])
        (empty / "Nuevo.cbr").touch()
        panel.refresh_folder_button.click()
        self.assertEqual(panel.group, shelf)
        self.assertEqual(panel.model.rowCount(), 2)

        (empty / "Otro.cbz").touch()
        (empty / "Secuela").mkdir()
        (empty / "Secuela" / "Tomo.pdf").touch()
        self.window.show()
        panel.title_query.setFocus()
        self.app.processEvents()
        QTest.keyClick(panel.title_query, Qt.Key_F5)
        self.assertEqual(panel.group, shelf)
        self.assertEqual(panel.model.rowCount(), 3)
        self.assertEqual(dict(panel.catalog.files())[str(empty / "Secuela" / "Tomo.pdf")], shelf + "/Secuela")

    def test_refresh_legacy_empty_folder_from_sibling_or_user_choice(self):
        panel = self.window.collection
        catalog = panel.catalog
        parent = catalog.add_shelf("", "Cómics")
        sibling = catalog.add_shelf(parent, "Anterior")
        empty = catalog.add_shelf(parent, "Extraído")
        physical = self.root / "Cómics"
        for folder in ("Anterior", "Extraído"):
            (physical / folder).mkdir(parents=True)
        old = physical / "Anterior" / "Uno.cbr"
        old.touch()
        catalog.add([old], sibling)
        new = physical / "Extraído" / "Nuevo.cbr"
        new.touch()
        panel.reload()
        panel.tree.setCurrentItem(panel.shelf_nodes[empty])
        with patch.object(QFileDialog, "getExistingDirectory") as chooser:
            panel.refresh_folder()
            chooser.assert_not_called()
        self.assertEqual(dict(catalog.files())[str(new)], empty)
        self.assertEqual(catalog.folder_sources(empty), [new.parent])

        manual = catalog.add_shelf("", "Virtual")
        custom = self.root / "Ubicación distinta"
        custom.mkdir()
        title = custom / "Manual.pdf"
        title.touch()
        panel.reload()
        panel.tree.setCurrentItem(panel.shelf_nodes[manual])
        with patch.object(QFileDialog, "getExistingDirectory", return_value=str(custom)) as chooser:
            panel.refresh_folder()
            chooser.assert_called_once()
        self.assertEqual(dict(catalog.files())[str(title)], manual)

    def test_ebook_progress_and_bookmark_from_collection(self):
        from PySide6.QtWidgets import QDialog
        path = self.root / "Capítulos.txt"
        path.write_text("Un párrafo de la novela.\n" * 360, encoding="utf-8")
        window = self.window
        window.catalog.add([path])
        window.collection.format_filter.setCurrentText("TXT")
        window.collection.reload_files()
        self.assertEqual(window.collection.model.item(0).data(), str(path))
        window.collection.opened.emit(str(path))
        window.go(2)
        with patch.object(QDialog, "exec", return_value=QDialog.Accepted):
            window.mark_dialog(str(path), 2, "Encuentro", "escena", True)
        window.go(3)
        window.home()
        window.open_book(str(path))
        self.assertEqual(window.index, 3)
        window.home()
        page, = window.db.execute("SELECT page FROM bookmarks WHERE path=? AND name='Encuentro'", (str(path),)).fetchone()
        window.open_book(str(path), page)
        self.assertEqual(window.index, 2)

    def test_recursive_import_and_independent_favorites(self):
        root = self.root / "Serie"
        deepest = root / "Extras" / "Más"
        deepest.mkdir(parents=True)
        (root / "Vacía").mkdir()
        books = [root / "A.pdf", deepest.parent / "B.cbz", deepest / "C.cbr"]
        for path in [*books, deepest / "Notas.ini"]:
            path.touch()
        collection = self.window.collection
        tabs = self.window.tabs
        self.assertEqual(
            [tabs.tabText(i) for i in range(tabs.count())],
            ["Mi colección", "Favoritos", "Escenas y vistos", "HT", "PE", "Conversor"],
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

    def test_pointer_over_folder_marks_keeps_selection_until_click(self):
        w = self.window
        panel = w.collection
        tree = panel.tree
        first = w.catalog.add_shelf("", "Uno")
        other = w.catalog.add_shelf("", "Dos")
        w.home()
        w.show()
        self.app.processEvents()

        def folder_rect(shelf):
            return tree.visualRect(tree.indexFromItem(panel.shelf_nodes[shelf], 0))

        def click_folder(shelf):
            QTest.mouseClick(tree.viewport(), Qt.LeftButton, pos=folder_rect(shelf).center())

        def marks():
            return next((fav, read) for name, _, fav, read in w.catalog.shelf_entries()
                        if name == other)

        click_folder(first)
        for column in (1, 2):
            pos = tree.visualRect(tree.indexFromItem(panel.shelf_nodes[other], column)).center()
            QTest.mouseMove(tree.viewport(), pos)
            QTest.qWait(450)
            self.assertEqual(panel.group, first)
            self.assertEqual(tree.selectedItems(), [panel.shelf_nodes[first]])
            self.assertEqual(marks(), (0, 0))
        for column, expected in ((1, (1, 0)), (2, (1, 1))):
            pos = tree.visualRect(tree.indexFromItem(panel.shelf_nodes[other], column)).center()
            QTest.mouseClick(tree.viewport(), Qt.LeftButton, pos=pos)
            self.assertEqual(panel.group, first)
            self.assertEqual(marks(), expected)
        click_folder(other)
        self.assertEqual(panel.group, other)

    def test_folder_marks_and_settings(self):
        w = self.window
        c, fav = w.collection, w.favorites
        parent = w.catalog.add_shelf("", "Saga_%")
        child = w.catalog.add_shelf(parent, "Extras")
        outside = w.catalog.add_shelf("", "Saga_% 2")
        books = [self.root / f"{i}.cbz" for i in range(3)]
        for book, shelf in zip(books, (parent, child, outside)):
            book.touch()
            w.catalog.add([book], shelf)
            w.db.execute("INSERT INTO recent VALUES(?,7,42)", (str(book),))
        w.db.commit()
        w.home()
        w.show()
        self.app.processEvents()

        def click(panel, shelf, column):
            tree = panel.tree
            pos = tree.visualRect(tree.indexFromItem(panel.shelf_nodes[shelf], column)).center()
            QTest.mouseClick(tree.viewport(), Qt.LeftButton, pos=pos)

        def marks():
            return {s: (fav, read) for s, _, fav, read in w.catalog.shelf_entries()}

        click(c, parent, 1)
        self.assertEqual(w.catalog.favorites(), [])
        self.assertEqual(c.group, "")
        w.tabs.setCurrentWidget(fav)
        fav.tree.setCurrentItem(fav.shelf_nodes[parent])
        self.assertEqual({fav.model.item(i).data() for i in range(2)}, set(map(str, books[:2])))
        click(fav, parent, 2)
        self.assertEqual(marks(), {parent: (1, 1), child: (0, 1), outside: (0, 0)})
        self.assertEqual([w.catalog.bibliography(b)[1:] for b in books[:2]], [(2, 8), (2, 8)])
        click(fav, parent, 2)
        self.assertEqual([w.catalog.bibliography(b)[1:] for b in books[:2]], [(0, 0), (0, 0)])
        self.assertEqual(dict(w.catalog.recents())[str(books[2])], 7)

        def configure(dialog):
            self.assertEqual(dialog.windowTitle(), "Ajustes")
            self.assertEqual(dialog.choices["favorite"].currentIndex(), 0)
            self.assertEqual(dialog.choices["is_read"].currentIndex(), 1)
            dialog.choices["favorite"].setCurrentIndex(1)
            dialog.choices["is_read"].setCurrentIndex(0)
            dialog.accept()
            return dialog.result()

        with patch.object(SettingsDialog, "exec", configure):
            w.settings_button.click()
        self.assertEqual(marks()[child], (0, 0))
        w.tabs.setCurrentWidget(c)
        click(c, parent, 2)
        self.assertEqual(marks()[parent], (1, 1))
        self.assertEqual(marks()[child], (0, 0))
        self.assertEqual(w.catalog.bibliography(books[0])[1:], (0, 0))
        click(c, parent, 1)
        click(c, parent, 1)
        self.assertEqual(set(w.catalog.favorites()), set(map(str, books[:2])))
        self.assertEqual(marks(), {parent: (1, 1), child: (1, 0), outside: (0, 0)})
        w.tabs.setCurrentWidget(fav)
        fav.tree.setCurrentItem(fav.shelf_nodes[parent])
        click(fav, parent, 1)
        self.assertEqual(fav.group, "")
        self.assertEqual(w.catalog.favorites(), [])
        self.assertTrue(fav.folder_panel.isHidden())
        c.settings.sync()
        saved = QSettings(c.settings.fileName(), QSettings.IniFormat)
        dialog = SettingsDialog(saved)
        dialog.choices["favorite"].setCurrentIndex(0)
        dialog.reject()
        self.assertTrue(includes_contents(saved, "favorite"))
        self.assertFalse(includes_contents(saved, "is_read"))

    def test_completion_dates_in_folders_details_and_backups(self):
        w = self.window
        c = w.collection
        shelf = w.catalog.add_shelf("", "Serie")
        child = w.catalog.add_shelf(shelf, "Extras")
        a, b = self.root / "A.cbz", self.root / "B.pdf"
        for path, group in ((a, shelf), (b, child)):
            path.touch()
            w.catalog.add([path], group)
        now = 1700000000
        w.db.create_function("unixepoch", 0, lambda: now)

        def file_dates():
            return [
                t for t, in w.db.execute("SELECT completed_at FROM library_files ORDER BY path")
            ]

        def folder_dates():
            return [t for t, in w.db.execute("SELECT completed_at FROM shelves ORDER BY name")]

        w.catalog.set_state([a], 2)
        first = now
        now += 60
        w.home()
        c.view.setCurrentText("Detalles")
        c.tree.setCurrentItem(c.shelf_nodes[shelf])
        c.mark_folder(shelf, "is_read", True)
        col = list(DETAIL_COLUMNS).index("completed_at")
        self.assertEqual(file_dates(), [first, now])
        self.assertEqual(folder_dates(), [now, now])
        self.assertEqual(c.model.item(0, col).text(), completion_text(first))
        self.assertIn(completion_text(now), c.folder_completion.text())
        self.assertFalse(c.folder_completion.isHidden())
        backup = self.root / "Fecha.blibrary"
        export_library(w.db, backup)
        c.mark_folder(shelf, "is_read", False)
        self.assertEqual(file_dates(), [None, None])
        self.assertEqual(folder_dates(), [None, None])
        self.assertTrue(c.folder_completion.isHidden())
        self.assertEqual(c.model.item(0, col).text(), "")
        restore_library(w.db, read_backup(backup), {})
        self.assertEqual(file_dates(), [first, now])
        self.assertEqual(folder_dates(), [now, now])
        w.catalog.set_shelf_mark(shelf, "is_read", False, recursive=False)
        self.assertEqual(folder_dates(), [None, now])
        self.assertEqual(file_dates(), [first, now])
        fields, _, page = w.catalog.bibliography(a)
        w.catalog.save_bibliography(a, fields, 1, page)
        self.assertIsNone(file_dates()[0])
        now += 90
        w.catalog.save_bibliography(a, fields, 2, page)
        self.assertEqual(file_dates()[0], now)
        previous = json.loads(backup.read_text("utf8"))
        previous["version"] = 3
        for table in ("library_files", "shelves"):
            for row in previous["tables"][table]:
                row.pop()
        backup.write_text(json.dumps(previous), "utf8")
        restore_library(w.db, read_backup(backup), {})
        c.reload()
        self.assertEqual(c.model.item(0, col).text(), "Sin registrar")
        self.assertIn("Fecha sin registrar", c.folder_completion.text())
        w.catalog.set_state([a], 2)
        self.assertEqual(file_dates(), [None, None])

    def test_folder_marks_backup_and_legacy_defaults(self):
        w = self.window
        shelf = w.catalog.add_shelf("", "Vacía")
        w.catalog.set_series(shelf, True)
        for mark in ("favorite", "is_read"):
            w.catalog.set_shelf_mark(shelf, mark, True, recursive=False)
        copy = self.root / "carpetas.blibrary"
        export_library(w.db, copy)
        tables = read_backup(copy)
        w.db.execute("DELETE FROM shelves")
        w.db.commit()
        restore_library(w.db, tables, {})
        self.assertEqual(w.catalog.shelf_entries(), [(shelf, 1, 1, 1)])
        legacy = json.loads(copy.read_text("utf8"))
        legacy["tables"]["shelves"][0] = [shelf, 1]
        for version in (1, 2):
            legacy["version"] = version
            copy.write_text(json.dumps(legacy), "utf8")
            restore_library(w.db, read_backup(copy), {})
            self.assertEqual(w.catalog.shelf_entries(), [(shelf, 1, 0, 0)])

    def test_next_read_survives_another_book_and_opens_the_ordered_volume(self):
        w = self.window
        shelf = w.catalog.add_shelf("", "Manga")
        volumes = [self.root / name for name in ("Uno.txt", "Dos.txt", "Tres.txt")]
        other = self.root / "Otra lectura.txt"
        for path in [*volumes, other]:
            path.write_text("Una escena de prueba.\n" * 500, encoding="utf-8")
        w.catalog.add(volumes, shelf)
        w.catalog.add([other])
        w.catalog.set_series(shelf, True)
        w.catalog.order_volumes(shelf, [str(volumes[i]) for i in (1, 0, 2)])
        w.catalog.set_state([volumes[1]], 2)
        w.open_book(other)
        w.home()
        panel = w.collection
        self.assertEqual(panel.recommendation, (str(volumes[0]), "Uno", shelf))
        self.assertEqual(w.collection_header.path, str(other))
        panel.next_read.click()
        self.assertEqual(w.path, str(volumes[0]))
        w.home()
        w.catalog.set_state(volumes, 2)
        panel.reload()
        self.assertTrue(panel.next_read.isHidden())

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
        stamp = w.db.execute(
            "SELECT completed_at FROM library_files WHERE path=?", (str(books[0]),)
        ).fetchone()[0]
        self.assertIsInstance(stamp, int)
        w.db.create_function("unixepoch", 0, lambda: stamp + 90)
        w.go(0)
        w.go(1)
        self.assertEqual(
            w.db.execute(
                "SELECT completed_at FROM library_files WHERE path=?", (str(books[0]),)
            ).fetchone()[0],
            stamp,
        )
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

    def test_edit_bibliography_and_resume_from_the_collection(self):
        w = self.window
        book = self.root / "archivo-007.cbz"
        image = io.BytesIO()
        Image.new("RGB", (8, 8)).save(image, format="PNG")
        with zipfile.ZipFile(book, "w") as archive:
            for n in range(4):
                archive.writestr(f"{n}.png", image.getvalue())
        w.catalog.add([book])
        menu = QMenu()
        w.collection.fill_actions(menu, [str(book)])
        action = next(a for a in menu.actions() if a.text() == "Ficha bibliográfica…")

        def edit(dialog):
            self.assertEqual(dialog.page.maximum(), 4)
            dialog.inputs["title"].setText("Órbita perdida")
            dialog.inputs["work_type"].setCurrentText("Manga")
            dialog.inputs["publisher"].setText("Luna")
            dialog.inputs["publication_date"].setText("2023-02-29")
            with patch.object(QMessageBox, "warning") as warning:
                dialog.accept()
                warning.assert_called_once()
            self.assertFalse(w.catalog.bibliography(book)[0]["title"])
            dialog.inputs["publication_date"].setText("2024-02-29")
            dialog.page.setValue(3)
            self.assertEqual(dialog.state.currentText(), "En lectura")
            dialog.accept()
            return dialog.result()

        with patch.object(BibliographyDialog, "exec", edit):
            action.trigger()
        self.assertEqual(w.catalog.recents(), [])
        for query in ("orbita", "archivo 7"):
            w.collection.title_query.setText(query)
            self.assertEqual(w.collection.model.item(0).text(), "Órbita perdida")
        w.open_book(str(book))
        self.assertEqual(w.index, 2)
        self.assertIn("Órbita perdida", w.windowTitle())
        w.home()
        self.assertEqual(w.seen.topLevelItem(0).text(0), "Órbita perdida")
        before = w.db.execute("SELECT * FROM recent").fetchall()
        dialog = BibliographyDialog(w.catalog, book)
        self.assertEqual(dialog.page.value(), 3)
        self.assertEqual(dialog.inputs["publisher"].text(), "Luna")
        dialog.inputs["publisher"].setText("Sol")
        dialog.state.setCurrentText("Terminado")
        dialog.accept()
        self.assertEqual(w.db.execute("SELECT * FROM recent").fetchall(), before)
        self.assertEqual(w.catalog.bibliography(book)[1:], (2, 3))
        book.unlink()
        dialog = BibliographyDialog(w.catalog, book)
        dialog.state.setCurrentText("Sin empezar")
        dialog.reject()
        self.assertEqual(w.catalog.bibliography(book)[1:], (2, 3))
        dialog = BibliographyDialog(w.catalog, book)
        dialog.state.setCurrentText("Sin empezar")
        dialog.accept()
        self.assertEqual(w.catalog.bibliography(book)[1:], (0, 0))
        self.assertEqual(w.catalog.recents(), [(str(book), 0)])

    def test_details_show_the_whole_record_and_remember_columns(self):
        w = self.window
        c = w.collection
        path = self.root / "Órbita.cbz"
        path.touch()
        w.catalog.add([path])
        w.catalog.set_favorite([path], True)
        fields, _, _ = w.catalog.bibliography(path)
        fields.update({key: key + " á" for key in fields})
        fields.update(work_type="Manga", publication_date="2020-05", notes="Uno\nDos")
        w.catalog.save_bibliography(path, fields, 1, 9)
        w.home()
        w.show()
        c.view.setCurrentText("Detalles")
        self.app.processEvents()
        self.assertTrue(c.columns_button.isVisible())
        keys = list(DETAIL_COLUMNS)

        def cell(key):
            return c.model.item(0, keys.index(key))

        for i, key in enumerate(keys):
            self.assertFalse(c.details.isColumnHidden(i))
            self.assertEqual(c.model.headerData(i, Qt.Horizontal), DETAIL_COLUMNS[key])
        for key, value in fields.items():
            self.assertEqual(cell(key).text(), " ".join(value.splitlines()))
        self.assertEqual(cell("notes").toolTip(), fields["notes"])
        self.assertEqual(cell("page").text(), "9")
        self.assertEqual(cell("read_state").text(), "En lectura")
        idx = cell("title").index()
        c.toggle_read(idx)
        self.assertEqual(cell("read_state").text(), "Terminado")
        self.assertRegex(cell("completed_at").text(), r"^\d{2}/\d{2}/\d{4} \d{2}:\d{2}:\d{2}$")
        self.assertEqual(cell("page").text(), "9")
        c.toggle_read(idx)
        self.assertEqual(cell("page").text(), "Sin registrar")
        self.assertEqual(cell("completed_at").text(), "")

        def choose(dialog):
            checks = dialog.findChildren(QCheckBox)
            for check in checks:
                check.setChecked(False)
            apply = next(b for b in dialog.findChildren(QPushButton) if b.text() == "Aplicar")
            self.assertFalse(apply.isEnabled())
            next(ch for ch in checks if ch.text() == "Editorial").setChecked(True)
            apply.click()
            return dialog.result()

        with patch.object(QDialog, "exec", choose):
            c.columns_button.click()
        c.title_query.setText("orbita")
        self.assertEqual(
            [k for i, k in enumerate(keys) if not c.details.isColumnHidden(i)], ["publisher"]
        )
        c.details.setCurrentIndex(cell("publisher").index())
        self.assertEqual(c.selected(), [str(path)])
        w.tabs.setCurrentWidget(w.favorites)
        fav = w.favorites
        fav.view.setCurrentText("Detalles")
        self.assertTrue(fav.details.isColumnHidden(0))
        self.assertFalse(fav.details.isColumnHidden(keys.index("publisher")))
        c.settings.sync()
        stored = QSettings(c.settings.fileName(), QSettings.IniFormat)
        with patch("collection.QSettings", return_value=stored):
            reopened = Collection(w.catalog)
        self.addCleanup(reopened.close)
        self.assertTrue(reopened.details.isColumnHidden(0))

        def show_all(dialog):
            buttons = {b.text(): b for b in dialog.findChildren(QPushButton)}
            buttons["Mostrar todo"].click()
            self.assertTrue(all(ch.isChecked() for ch in dialog.findChildren(QCheckBox)))
            buttons["Cancelar"].click()
            return dialog.result()

        with patch.object(QDialog, "exec", show_all):
            fav.columns_button.click()
        self.assertTrue(fav.details.isColumnHidden(0))

        def restore(dialog):
            buttons = {b.text(): b for b in dialog.findChildren(QPushButton)}
            buttons["Mostrar todo"].click()
            buttons["Aplicar"].click()
            return dialog.result()

        with patch.object(QDialog, "exec", restore):
            fav.columns_button.click()
        w.tabs.setCurrentWidget(c)
        self.assertTrue(all(not c.details.isColumnHidden(i) for i in range(len(keys))))
        c.view.setCurrentText("Lista")
        self.assertFalse(c.columns_button.isVisible())
        self.assertEqual(w.catalog.bibliography(path)[0], fields)

    def test_export_collection_from_toolbar_with_selected_fields(self):
        w = self.window
        shelf = w.catalog.add_shelf("", "Órbita")
        extras = w.catalog.add_shelf(shelf, "Extras")
        w.catalog.set_series(shelf, True)
        root, one, two, extra = [
            self.root / name for name in ("Sol.pdf", "Tomo 1.cbz", "Tomo 2.cbz", "Epílogo.cbr")
        ]
        for book, folder in ((root, ""), (one, shelf), (two, shelf), (extra, extras)):
            book.touch()
            w.catalog.add([book], folder)
        w.catalog.order_volumes(shelf, [str(two), str(one)])
        fields, _, _ = w.catalog.bibliography(extra)
        fields.update(
            title="El final", publisher="Ediciones Luna", notes="Nota privada\nSegunda línea"
        )
        w.catalog.save_bibliography(extra, fields, 1, 5)
        extra.unlink()
        expected = [
            "Sol.pdf",
            "Órbita/",
            "    Tomo 2.cbz",
            "    Tomo 1.cbz",
            "    Extras/",
            "        Epílogo.cbr",
        ]
        output = self.root / "Colección.txt"
        w.collection.title_query.setText("Sin coincidencias")
        action = next(a for a in w.transfer.menu().actions() if a.text() == "Exportar listado…")

        def operate(dialog):
            self.assertEqual(dialog.preview.toPlainText().splitlines(), expected)
            dialog.mode.setCurrentIndex(1)
            complete = dialog.preview.toPlainText()
            for label in LIST_FIELDS.values():
                self.assertIn(f"{label}: ", complete)
            self.assertIn("Notas: Nota privada\n                Segunda línea", complete)
            self.assertIn("Leído hasta la página: 5", complete)
            dialog.mode.setCurrentIndex(2)
            for key, check in dialog.checks.items():
                check.setChecked(key in ("title", "publisher", "page"))
            preview = dialog.preview.toPlainText()
            self.assertIn("            Título: El final", preview)
            self.assertIn("            Editorial: Ediciones Luna", preview)
            self.assertNotIn("Nota privada", preview)
            self.assertNotIn("Autoría", preview)
            with patch.object(QFileDialog, "exec", return_value=QDialog.Rejected):
                dialog.export()
            self.assertFalse(output.exists())
            with patch.object(QFileDialog, "exec", return_value=QDialog.Accepted), patch.object(
                QFileDialog, "selectedFiles", return_value=[str(output)]
            ):
                dialog.export()
            self.assertEqual(output.read_text("utf8"), preview + "\n")
            return dialog.result()

        with patch.object(ListingDialog, "exec", operate):
            action.trigger()
        self.assertEqual(w.collection.status.text(), "Listado exportado.")

    def test_listing_empty_and_long_preview(self):
        records = collection_records(self.window.db)
        dlg = ListingDialog(records)
        self.assertFalse(
            next(b for b in dlg.findChildren(QPushButton) if b.text() == "Exportar…").isEnabled()
        )
        book = self.root / "Gran libro.pdf"
        book.touch()
        catalog = self.window.catalog
        catalog.add([book])
        fields, _, _ = catalog.bibliography(book)
        fields["notes"] = "Á" * 18000 + "Última nota"
        catalog.save_bibliography(book, fields, 2, 0)
        records = collection_records(self.window.db)
        dlg = ListingDialog(records)
        dlg.mode.setCurrentIndex(1)
        self.assertIn("Vista previa parcial", dlg.preview.toPlainText())
        path = self.root / "listado.txt"
        save_listing(path, listing_lines(records, dlg.selected_fields()))
        self.assertIn("Última nota", path.read_text("utf8"))
        with self.assertRaises(ValueError):
            save_listing(book, iter(["texto"]))
        self.assertEqual(book.read_bytes(), b"")

    def test_bibliography_backup_versions(self):
        w = self.window
        book = self.root / "Tomo 1.cbz"
        book.touch()
        w.catalog.add([book])
        fields, _, _ = w.catalog.bibliography(book)
        fields.update(title="El viaje", publisher="Sur", publication_date="1989-03", isbn="00123")
        w.catalog.save_bibliography(book, fields, 1, 2)
        copy = self.root / "biblioteca.blibrary"
        export_library(w.db, copy)
        tables = read_backup(copy)
        new = self.root / "otro.cbz"
        restore_library(w.db, tables, {book: new})
        self.assertEqual(w.catalog.bibliography(new), (fields, 1, 2))
        legacy = json.loads(copy.read_text("utf8"))
        legacy["version"] = 1
        legacy["tables"]["library_files"][0] = legacy["tables"]["library_files"][0][:5]
        copy.write_text(json.dumps(legacy), "utf8")
        restore_library(w.db, read_backup(copy), {})
        blank, state, page = w.catalog.bibliography(book)
        self.assertFalse(any(blank.values()))
        self.assertEqual((state, page), (1, 2))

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
                for _ in range(60):
                    if fav.model.rowCount() == 0:
                        break
                    QTest.qWait(50)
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

    def test_remove_one_seen_entry_keeps_other_titles_and_reading_data(self):
        w = self.window
        first, second = [self.root / name for name in ("Uno.cbz", "Dos.cbz")]
        for path in (first, second):
            path.touch()
        w.catalog.add([first, second])
        w.catalog.set_favorite([first], True)
        with w.db:
            w.db.executemany("INSERT INTO recent VALUES(?,?,?)",
                             [(str(first), 4, 200), (str(second), 2, 100)])
            w.db.execute("INSERT INTO bookmarks VALUES(?,4,'Escena','')", (str(first),))
        w.home()
        w.tabs.setCurrentWidget(w.library)
        self.assertFalse(w.remove_seen.isEnabled())
        row = w.seen.topLevelItem(0)
        self.assertEqual(row.data(0, Qt.UserRole), str(first))
        w.seen.setCurrentItem(row)
        self.assertTrue(w.remove_seen.isEnabled())
        w.remove_seen.click()
        self.assertEqual(w.catalog.recents(), [(str(second), 2)])
        self.assertEqual(w.seen.topLevelItemCount(), 1)
        self.assertFalse(w.remove_seen.isEnabled())
        self.assertEqual(w.db.execute("SELECT page FROM recent WHERE path=?", (str(first),)).fetchone(), (4,))
        self.assertEqual(w.catalog.favorites(), [str(first)])
        self.assertEqual(w.search.list.topLevelItemCount(), 1)
        self.assertTrue(first.exists())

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
