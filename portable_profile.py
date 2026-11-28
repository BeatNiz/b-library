"""Ubicación y traslado del perfil de escritorio de B-Library."""

import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import QSettings


def portable_root():
    if getattr(sys, "frozen", False):
        root = Path(sys.executable).resolve().parent
        if Path(sys._MEIPASS) == root / "_internal":
            return root
    return None


def _publish_first(snapshot, target):
    try:
        snapshot.rename(target)
    except FileExistsError:
        # En Windows otra edición puede haber publicado el mismo perfil.
        pass


def _seed_settings(directory):
    target = directory / "ajustes.ini"
    if target.exists():
        return
    with TemporaryDirectory(dir=directory) as tmp:
        snapshot = Path(tmp) / target.name
        snapshot.touch()
        settings = QSettings(str(snapshot), QSettings.IniFormat)
        installed = QSettings("BeatNiz", "B-Library")
        for key in installed.allKeys():
            settings.setValue(key, installed.value(key))
        legacy = QSettings("BeatNiz", "B-Reader")
        for key in ("catalog/view", "favorites/view"):
            if not settings.contains(key) and legacy.contains(key):
                settings.setValue(key, legacy.value(key))
        settings.sync()
        if settings.status() != QSettings.NoError:
            raise OSError(f"No se pudieron guardar los ajustes en {directory}")
        del settings
        _publish_first(snapshot, target)


def library_database():
    local = Path(os.environ.get("LOCALAPPDATA", Path.home()))
    installed = local / "B-Library" / "lecturas.sqlite3"
    previous = local / "B-Reader" / installed.name
    root = portable_root()
    target = root / "Datos" / installed.name if root else installed
    target.parent.mkdir(parents=True, exist_ok=True)
    if root:
        _seed_settings(target.parent)
        if installed.is_file():
            previous = installed
    if not target.exists() and previous.is_file():
        with TemporaryDirectory(dir=target.parent) as tmp:
            snapshot = Path(tmp) / target.name
            with closing(sqlite3.connect(previous.as_uri() + "?mode=ro", uri=True)) as src:
                with closing(sqlite3.connect(snapshot)) as dst:
                    src.backup(dst)
            _publish_first(snapshot, target)
    return target


def relocate_catalog(db, root):
    """Actualiza los enlaces internos antes de recuperar movimientos pendientes."""
    row = db.execute("SELECT value FROM library_options WHERE key='portable_root'").fetchone()
    if row and Path(row[0]) == root:
        return
    if row:
        previous = Path(row[0])

        def stage(value):
            path = Path(value)
            if path.is_relative_to(previous):
                return ":portable:/" + path.relative_to(previous).as_posix()
            return value

        columns = (("library_files", "path"), ("recent", "path"), ("bookmarks", "path"),
                   ("reading_modes", "path"), ("library_moves", "src"), ("library_moves", "dst"),
                   ("shelf_sources", "path"))
        # Dos fases para permitir el traslado incluso a una subcarpeta del origen.
        db.create_function("portable_stage", 1, stage)
        db.create_function("portable_finish", 1, lambda p: str(root / p[len(":portable:/"):]))
        try:
            for table, col in columns:
                db.execute(f"UPDATE {table} SET {col}=portable_stage({col})")
                db.execute(f"UPDATE {table} SET {col}=portable_finish({col}) "
                           f"WHERE {col} LIKE ':portable:/%'")
        finally:
            db.create_function("portable_stage", 1, None)
            db.create_function("portable_finish", 1, None)
    db.execute("INSERT OR REPLACE INTO library_options(key,value) VALUES('portable_root',?)",
               (str(root),))
