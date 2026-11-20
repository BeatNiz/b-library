"""Regression tests for moving library files without losing reading history."""

import sqlite3
import tempfile
import unittest
from pathlib import Path

from catalog import Catalog, contents_hash


class CentralizationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.destination = self.root / "destination"
        self.destination.mkdir()
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript(
            "CREATE TABLE recent(path TEXT PRIMARY KEY, page INTEGER, used INTEGER);"
            "CREATE TABLE reading_modes(path TEXT PRIMARY KEY, manga INTEGER, spread INTEGER);"
            "CREATE TABLE bookmarks(path TEXT, page INTEGER, name TEXT, tags TEXT, PRIMARY KEY(path,page));"
        )
        self.catalog = Catalog(self.db)
        self.shelf = self.catalog.add_shelf("", "Serie 1")

    def add_book(self, directory, shelf):
        source = self.root / directory / "comic.cbz"
        source.parent.mkdir()
        source.write_bytes(directory.encode())
        self.catalog.add([source], shelf)
        return source

    def test_move_preserves_duplicates_and_nested_shelves(self):
        first = self.add_book("one", self.shelf)
        second = self.add_book("two", self.shelf)
        sub = self.catalog.add_shelf(self.shelf, "Extras")
        third = self.add_book("three", sub)
        outside = self.add_book("outside", "")
        taken = self.destination / self.shelf / first.name
        taken.parent.mkdir()
        taken.write_bytes(b"existing")
        with self.db:
            self.db.execute("INSERT INTO bookmarks VALUES(?, 2, 'Escena', 'Luna')", (str(first),))
            self.db.execute("INSERT INTO recent VALUES(?, 2, 100)", (str(first),))
            self.db.execute("INSERT INTO reading_modes VALUES(?, 1, 1)", (str(first),))

        plan = self.catalog.plan(self.shelf, self.destination)
        self.catalog.centralize(self.shelf, self.destination, plan, lambda *_: None)
        moved = dict(plan[1])
        self.assertEqual(moved[third], taken.parent / "Extras" / third.name)
        self.assertNotEqual(moved[first], moved[second])
        for original, destination in moved.items():
            self.assertEqual(destination.read_bytes(), original.parent.name.encode())
            self.assertFalse(original.exists())
        self.assertEqual(taken.read_bytes(), b"existing")
        self.assertTrue(outside.is_file())
        self.assertEqual(self.catalog.plan(self.shelf, self.destination)[1], [])
        for table, expected in (
            ("bookmarks", (2, "Escena", "Luna")),
            ("recent", (2, 100)),
            ("reading_modes", (1, 1)),
        ):
            self.assertEqual(
                self.db.execute(f"SELECT * FROM {table}").fetchone(), (str(moved[first]), *expected)
            )

    def test_destination_created_after_preview(self):
        source = self.add_book("original", self.shelf)
        plan = self.catalog.plan(self.shelf, self.destination)
        target = plan[1][0][1]
        target.parent.mkdir()
        target.write_bytes(b"new arrival")
        with self.assertRaises(ValueError):
            self.catalog.centralize(self.shelf, self.destination, plan, lambda *_: None)
        self.assertTrue(source.exists())
        self.assertEqual(target.read_bytes(), b"new arrival")

    def test_recover_after_filesystem_move_before_database_commit(self):
        source = self.add_book("original", self.shelf)
        target = self.destination / source.name
        with self.db:
            self.db.execute(
                "INSERT INTO library_moves VALUES(?,?,?)",
                (str(source), str(target), contents_hash(source)),
            )
        source.rename(target)
        recovered = Catalog(self.db)
        self.assertEqual(recovered.files(), [(str(target), self.shelf)])
        self.assertFalse(self.db.execute("SELECT 1 FROM library_moves").fetchall())


if __name__ == "__main__":
    unittest.main()
