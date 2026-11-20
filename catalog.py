"""Virtual library and recoverable Windows file moves."""

import ctypes
import hashlib
import os
import sqlite3
from pathlib import Path

FORMATS = {".pdf", ".cbr", ".cbz"}


def folder_name(name):
    name = name.strip()
    if (
        not name
        or name.endswith((".", " "))
        or os.path.isreserved(name)
        or any(c in '<>:"/\\|?*' or ord(c) < 32 for c in name)
    ):
        raise ValueError("Elige un nombre de carpeta válido para Windows.")
    return name


def contents_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


class Catalog:
    def __init__(self, db):
        self.db = db
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS shelves(name TEXT PRIMARY KEY COLLATE NOCASE)")
            db.execute(
                "CREATE TABLE IF NOT EXISTS library_files(path TEXT PRIMARY KEY COLLATE NOCASE, shelf TEXT NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS library_options(key TEXT PRIMARY KEY,value TEXT)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS library_moves(src TEXT PRIMARY KEY,dst TEXT NOT NULL,digest TEXT NOT NULL)"
            )
            columns = {row[1] for row in db.execute("PRAGMA table_info(library_files)")}
            if "favorite" not in columns:
                db.execute(
                    "ALTER TABLE library_files ADD COLUMN favorite INTEGER NOT NULL DEFAULT 0"
                )
            db.execute(
                "CREATE VIEW IF NOT EXISTS active_recent AS "
                "SELECT f.path, r.page, r.used, r.rowid AS sequence FROM recent r "
                "JOIN library_files f ON f.path=r.path WHERE r.used IS NOT NULL"
            )
            if not db.execute("SELECT 1 FROM library_options WHERE key='imported'").fetchone():
                db.execute(
                    "INSERT OR IGNORE INTO library_files(path,shelf) SELECT path,'' FROM recent UNION SELECT path,'' FROM bookmarks"
                )
                db.execute("INSERT INTO library_options VALUES('imported','1')")
        self.recover()

    def shelves(self):
        return [""] + [
            r[0] for r in self.db.execute("SELECT name FROM shelves ORDER BY name COLLATE NOCASE")
        ]

    def add_shelf(self, parent, name):
        shelf = "/".join(filter(None, (parent, folder_name(name))))
        with self.db:
            self.db.execute("INSERT INTO shelves VALUES(?)", (shelf,))
        return shelf

    def add(self, paths, shelf=""):
        with self.db:
            for path in paths:
                path = Path(path).resolve()
                if path.suffix.lower() not in FORMATS or not path.is_file():
                    raise ValueError(f"Archivo incompatible o ausente: {path}")
                self.db.execute(
                    "INSERT OR IGNORE INTO library_files(path,shelf) VALUES(?,?)",
                    (str(path), shelf),
                )

    def assign(self, paths, shelf):
        with self.db:
            self.db.executemany(
                "UPDATE library_files SET shelf=? WHERE path=?", ((shelf, str(p)) for p in paths)
            )

    def set_favorite(self, paths, enabled):
        with self.db:
            self.db.executemany(
                "UPDATE library_files SET favorite=? WHERE path=?",
                ((enabled, str(path)) for path in paths),
            )

    def recents(self, limit=-1):
        return self.db.execute(
            "SELECT path,page FROM active_recent ORDER BY used DESC,sequence DESC LIMIT ?", (limit,)
        ).fetchall()

    def hide_recent(self, paths=None):
        with self.db:
            if paths is None:
                self.db.execute("UPDATE recent SET used=NULL WHERE used IS NOT NULL")
            else:
                self.db.executemany(
                    "UPDATE recent SET used=NULL WHERE path=? COLLATE NOCASE",
                    ((str(p),) for p in paths),
                )

    def favorites(self):
        return [p for p, in self.db.execute("SELECT path FROM library_files WHERE favorite=1")]

    def forget(self, paths):
        with self.db:
            self._forget(list(paths))

    def _forget(self, paths):
        self.db.executemany(
            "UPDATE recent SET used=NULL WHERE path=? COLLATE NOCASE", ((str(p),) for p in paths)
        )
        self.db.executemany("DELETE FROM library_files WHERE path=?", ((str(p),) for p in paths))

    def recycle(self, path, move_to_trash):
        path = Path(path)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if not self.db.execute(
                "SELECT 1 FROM library_files WHERE path=?", (str(path),)
            ).fetchone():
                raise ValueError("El archivo ya no está en la colección.")
            if not path.is_absolute() or path.suffix.lower() not in FORMATS or not path.is_file():
                raise ValueError("No se encuentra el archivo original.")
            self._forget([path])
            # Roll back the library changes if the shell refuses to recycle the file.
            move_to_trash(path)

    def files(self):
        return self.db.execute(
            "SELECT path,shelf FROM library_files ORDER BY path COLLATE NOCASE"
        ).fetchall()

    def plan(self, shelf, destination):
        dest = Path(destination).resolve(strict=True)
        if not dest.is_dir():
            raise ValueError(f"Destino no válido: {dest}")
        folders = self.shelves()
        if shelf not in folders:
            raise ValueError("La carpeta virtual ya no existe.")

        def inside(s):
            return not shelf or s == shelf or s.startswith(shelf + "/")

        def directory(s):
            parts = s.split("/") if s else []
            if shelf:
                parts = parts[len(shelf.split("/")) - 1 :]
            for part in parts:
                folder_name(part)
            target = dest.joinpath(*parts)
            if target.resolve() != target or not target.is_relative_to(dest):
                raise ValueError(f"El destino contiene una redirección: {target}")
            if target.exists() and not target.is_dir():
                raise ValueError(f"Ya existe un archivo con el nombre de la carpeta: {target}")
            return target

        directories = [directory(s) for s in folders if inside(s)]
        used = set(directories)
        used.update(
            Path(r[0])
            for r in self.db.execute(
                "SELECT path FROM library_files UNION SELECT path FROM recent UNION SELECT path FROM bookmarks UNION SELECT path FROM reading_modes"
            )
        )
        moves = []
        for path, group in self.files():
            if not inside(group):
                continue
            src = Path(path)
            if not src.is_file() or src.is_symlink() or src.suffix.lower() not in FORMATS:
                raise ValueError(f"No se puede mover: {src}")
            target = directory(group) / src.name
            if target == src:
                continue
            number = 1
            while target in used or os.path.lexists(target):
                number += 1
                target = directory(group) / f"{src.stem} ({number}){src.suffix}"
            used.add(target)
            moves.append((src, target))
        return directories, moves

    def finish(self, src, dst):
        for table in ("recent", "reading_modes", "bookmarks", "library_files"):
            self.db.execute(
                f"UPDATE {table} SET path=? WHERE path=? COLLATE NOCASE", (str(dst), str(src))
            )
        self.db.execute("DELETE FROM library_moves WHERE src=?", (str(src),))

    def recover(self):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            for source, target, digest in self.db.execute(
                "SELECT src,dst,digest FROM library_moves"
            ).fetchall():
                src, dst = Path(source), Path(target)
                if src.is_file():
                    self.db.execute("DELETE FROM library_moves WHERE src=?", (source,))
                elif dst.is_file():
                    try:
                        matches = contents_hash(dst) == digest
                    except OSError:
                        continue
                    if matches:
                        self.finish(src, dst)

    def centralize(self, shelf, destination, preview, progress):
        # Recheck after confirmation, including newly created files and changed grouping.
        if self.plan(shelf, destination) != preview:
            raise ValueError("El contenido cambió. Revisa una nueva vista previa.")
        directories, moves = preview
        for directory in directories:
            directory.mkdir(parents=True, exist_ok=True)
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        move = kernel.MoveFileExW
        move.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint]
        for i, (src, dst) in enumerate(moves):
            progress(i, src)
            if dst.parent.resolve() != dst.parent:
                raise ValueError(f"El destino cambió: {dst.parent}")
            digest = contents_hash(src)
            with self.db:
                self.db.execute(
                    "INSERT INTO library_moves VALUES(?,?,?)", (str(src), str(dst), digest)
                )
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                if not self.db.execute(
                    "SELECT 1 FROM library_moves WHERE src=?", (str(src),)
                ).fetchone():
                    raise ValueError("Otra instancia ha modificado la operación.")
                # COPY_ALLOWED supports other volumes; omitting REPLACE_EXISTING protects collisions.
                if not move(str(src), str(dst), 0x2 | 0x8):
                    raise OSError(f"{src} → {dst}: {ctypes.WinError(ctypes.get_last_error())}")
                self.finish(src, dst)
            if src.exists():
                raise OSError(
                    f"Destino registrado: {dst}. Windows también conservó el original: {src}"
                )
        progress(len(moves), None)
