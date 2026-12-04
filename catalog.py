"""Virtual library and recoverable Windows file moves."""

from datetime import date, datetime
import ctypes
import hashlib
import os
import re
import unicodedata
import sqlite3
from pathlib import Path

from archives import ARCHIVE_FORMATS

from books import COMIC_TYPES, EBOOK_TYPES

FORMATS = {".pdf"} | COMIC_TYPES | EBOOK_TYPES
CATALOG_FORMATS = FORMATS | ARCHIVE_FORMATS
FILE_FILTER = "Libros y archivos comprimidos (" + " ".join("*" + ext for ext in sorted(CATALOG_FORMATS)) + ")"


STATES = ("Sin empezar", "En lectura", "Terminado")


# The column order is also the on-disk order in version 2 library backups.
BIB_FIELDS = {
    "title": "Título",
    "work_type": "Tipo de obra",
    "authors": "Autoría / guion",
    "artists": "Ilustración",
    "series_title": "Serie o colección",
    "volume": "Tomo o número",
    "publisher": "Editorial",
    "publication_date": "Fecha de publicación",
    "edition": "Edición",
    "language": "Idioma",
    "isbn": "ISBN",
    "notes": "Notas",
}
WORK_TYPES = ("", "Cómic", "Manga", "Libro", "Otro")


def completion_text(timestamp):
    return (
        datetime.fromtimestamp(timestamp).strftime("%d/%m/%Y %H:%M:%S")
        if timestamp is not None
        else ""
    )


def validate_bibliography(fields):
    if set(fields) != set(BIB_FIELDS) or any(
        not isinstance(value, str) or "\0" in value for value in fields.values()
    ):
        raise ValueError("La ficha contiene campos inválidos.")
    if fields["work_type"] not in WORK_TYPES:
        raise ValueError("Selecciona un tipo de obra válido.")
    value = fields["publication_date"]
    if value:
        try:
            if not re.fullmatch(r"[0-9]{4}(?:-[0-9]{2}(?:-[0-9]{2})?)?", value):
                raise ValueError
            date.fromisoformat(value + {4: "-01-01", 7: "-01", 10: ""}[len(value)])
        except ValueError:
            raise ValueError(
                "Introduce una fecha válida como AAAA, AAAA-MM o AAAA-MM-DD."
            ) from None


def search_terms(text):
    plain = "".join(
        c for c in unicodedata.normalize("NFD", text.casefold()) if not unicodedata.combining(c)
    )
    return [
        (part.lstrip("0") or "0") if part.isdecimal() else part
        for part in re.findall(r"[0-9]+|[^\W\d_]+", plain)
    ]


def matches_title(title, terms):
    words = search_terms(title)
    return all(
        any(word == term if term.isdecimal() else term in word for word in words) for term in terms
    )


def volume_key(row, title=""):
    path, position = row
    name = (title or Path(path).stem).casefold()
    natural = [int(chunk) if chunk.isdecimal() else chunk for chunk in re.split(r"(\d+)", name)]
    return (position is None, position or 0, natural, path.casefold())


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
    def __init__(self, db, *, portable_root=None):
        self.db = db
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS shelves(name TEXT PRIMARY KEY COLLATE NOCASE)")
            db.execute(
                "CREATE TABLE IF NOT EXISTS shelf_sources("
                "shelf TEXT COLLATE NOCASE, path TEXT COLLATE NOCASE, PRIMARY KEY(shelf,path))"
            )
            db.execute(
                "CREATE TRIGGER IF NOT EXISTS rename_shelf_sources AFTER UPDATE OF name ON shelves "
                "BEGIN UPDATE shelf_sources SET shelf=NEW.name WHERE shelf=OLD.name; END"
            )
            db.execute(
                "CREATE TRIGGER IF NOT EXISTS remove_shelf_sources AFTER DELETE ON shelves "
                "BEGIN DELETE FROM shelf_sources WHERE shelf=OLD.name; END"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS library_files(path TEXT PRIMARY KEY COLLATE NOCASE, shelf TEXT NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS library_options(key TEXT PRIMARY KEY,value TEXT)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS library_moves(src TEXT PRIMARY KEY,dst TEXT NOT NULL,digest TEXT NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS smart_collections("
                "name TEXT PRIMARY KEY COLLATE NOCASE, query TEXT NOT NULL, "
                "work_type TEXT NOT NULL, format TEXT NOT NULL, state INTEGER NOT NULL, "
                "favorite INTEGER NOT NULL)"
            )
            db.create_function("matches_field", 2, lambda field, query: matches_title(field, search_terms(query)),
                               deterministic=True)
            rule_columns = {row[1] for row in db.execute("PRAGMA table_info(smart_collections)")}
            for field in ("series_title", "authors", "publisher"):
                if field not in rule_columns:
                    db.execute(f"ALTER TABLE smart_collections ADD COLUMN {field} TEXT NOT NULL DEFAULT ''")
            columns = {row[1] for row in db.execute("PRAGMA table_info(library_files)")}
            if "metadata_checked" not in columns:
                db.execute("ALTER TABLE library_files ADD COLUMN metadata_checked INTEGER NOT NULL DEFAULT 0")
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
            if "read_state" not in columns:
                db.execute(
                    "ALTER TABLE library_files ADD COLUMN read_state INTEGER NOT NULL DEFAULT 0"
                )
                db.execute(
                    "UPDATE library_files SET read_state=1 WHERE EXISTS (SELECT 1 FROM recent WHERE library_files.path=recent.path)"
                )
            if "volume_order" not in columns:
                db.execute("ALTER TABLE library_files ADD COLUMN volume_order INTEGER")
            for field in BIB_FIELDS:
                if field not in columns:
                    db.execute(
                        f"ALTER TABLE library_files ADD COLUMN {field} TEXT NOT NULL DEFAULT ''"
                    )
            shelf_columns = {r[1] for r in db.execute("PRAGMA table_info(shelves)")}
            for column in ("is_series", "favorite", "is_read"):
                if column not in shelf_columns:
                    db.execute(
                        f"ALTER TABLE shelves ADD COLUMN {column} INTEGER NOT NULL DEFAULT 0"
                    )
            # Observe real state transitions, including automatic completion in the reader.
            # Restoring a row or migrating a legacy mark must preserve its (possibly unknown) date.
            for table, known, state, finished in (
                ("shelves", shelf_columns, "is_read", 1),
                ("library_files", columns, "read_state", 2),
            ):
                if "completed_at" not in known:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN completed_at INTEGER")
                db.execute(
                    f"CREATE TRIGGER IF NOT EXISTS {table}_completion AFTER UPDATE OF {state} ON {table} "
                    f"WHEN (NEW.{state}={finished}) <> (OLD.{state}={finished}) BEGIN "
                    f"UPDATE {table} SET completed_at=CASE WHEN NEW.{state}={finished} THEN unixepoch() END "
                    "WHERE rowid=NEW.rowid; END"
                )
            if portable_root is not None:
                from portable_profile import relocate_catalog
                relocate_catalog(db, portable_root)
        self.recover()

    def shelves(self):
        return [""] + [
            r[0] for r in self.db.execute("SELECT name FROM shelves ORDER BY name COLLATE NOCASE")
        ]

    def shelf_entries(self, favorites_only=False, *, with_completion=False):
        extra = ",completed_at" if with_completion else ""
        return self.db.execute(
            f"SELECT name,is_series,favorite,is_read{extra} FROM shelves "
            "WHERE (?=0 OR favorite=1) ORDER BY name COLLATE NOCASE",
            (favorites_only,),
        ).fetchall()

    def set_shelf_mark(self, shelf, mark, enabled, *, recursive):
        if mark not in ("favorite", "is_read"):
            raise ValueError("Marca de carpeta desconocida.")
        with self.db:
            row = self.db.execute(
                f"UPDATE shelves SET {mark}=? WHERE name=? RETURNING name", (bool(enabled), shelf)
            ).fetchone()
            if row is None:
                raise ValueError("La carpeta ya no está en la biblioteca.")
            if recursive:
                shelf = row[0]
                self.db.execute(
                    f"UPDATE shelves SET {mark}=? WHERE instr(name, ? || '/')=1",
                    (bool(enabled), shelf),
                )
                scope = "(shelf=? OR instr(shelf, ? || '/')=1)"
                if mark == "favorite":
                    self.db.execute(
                        f"UPDATE library_files SET favorite=? WHERE {scope}",
                        (bool(enabled), shelf, shelf),
                    )
                else:
                    self.db.execute(
                        f"UPDATE library_files SET read_state=? WHERE {scope}",
                        (2 if enabled else 0, shelf, shelf),
                    )
                    if not enabled:
                        self.db.execute(
                            f"UPDATE recent SET page=0 WHERE path COLLATE NOCASE IN "
                            f"(SELECT path FROM library_files WHERE {scope})",
                            (shelf, shelf),
                        )

    def add_shelf(self, parent, name):
        shelf = "/".join(filter(None, (parent, folder_name(name))))
        with self.db:
            self.db.execute("INSERT INTO shelves(name) VALUES(?)", (shelf,))
        return shelf

    def _import_file(self, path, shelf):
        added = self.db.execute(
            "INSERT OR IGNORE INTO library_files(path,shelf) VALUES(?,?)", (str(path), shelf)
        ).rowcount
        pending = self.db.execute(
            "UPDATE library_files SET metadata_checked=1 WHERE path=? AND metadata_checked=0",
            (str(path),),
        ).rowcount
        if pending:
            from embedded_metadata import read_fields
            fields = read_fields(path)
            if fields:
                updates = ", ".join(f"{key}=CASE WHEN {key}='' THEN ? ELSE {key} END" for key in fields)
                self.db.execute(f"UPDATE library_files SET {updates} WHERE path=?",
                                (*fields.values(), str(path)))
        return added

    def add(self, paths, shelf=""):
        with self.db:
            for path in paths:
                path = Path(path).resolve()
                if path.suffix.lower() not in CATALOG_FORMATS or not path.is_file():
                    raise ValueError(f"Archivo incompatible o ausente: {path}")
                self._import_file(path, shelf)

    def folder_sources(self, shelf):
        rows = self.db.execute("SELECT path FROM shelf_sources WHERE shelf=?", (shelf,)).fetchall()
        return [Path(path) for (path,) in rows]

    def infer_folder_source(self, shelf):
        """Detect a legacy imported directory from the matching portion of its virtual tree."""
        target = shelf.split("/")
        candidates = set()
        visited = set()
        for path, group in self.files():
            assigned = group.split("/")
            common = 0
            for left, right in zip(target, assigned):
                if left.casefold() != right.casefold():
                    break
                common += 1
            if not common:
                continue
            directory = Path(path).parent
            matched = len(assigned)
            for component in reversed(assigned):
                if directory.name.casefold() != component.casefold():
                    break
                directory = directory.parent
                matched -= 1
            if matched < common:
                candidate = directory.joinpath(*target[matched:])
                if candidate in visited:
                    continue
                visited.add(candidate)
                if candidate.is_dir() and not candidate.is_symlink() and not candidate.is_junction():
                    candidates.add(candidate.resolve())
                    if len(candidates) > 1:
                        return None
        return next(iter(candidates), None)

    def scan_folders(self, roots, shelf):
        known = {name.casefold(): name for name in self.shelves()}
        added = 0

        def fail(error):
            raise error

        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            for root in roots:
                root = root.resolve(strict=True)
                if not root.is_dir():
                    raise ValueError(f"No se puede abrir la carpeta: {root}")
                for directory, dirs, files in root.walk(on_error=fail):
                    dirs[:] = [name for name in dirs if not (directory / name).is_symlink()
                               and not (directory / name).is_junction()]
                    group = "/".join(filter(None, (shelf, *directory.relative_to(root).parts)))
                    parent, _, leaf = group.rpartition("/")
                    group = known.setdefault(
                        group.casefold(),
                        "/".join(filter(None, (known.get(parent.casefold(), parent), leaf))),
                    )
                    if group:
                        self.db.execute("INSERT OR IGNORE INTO shelves(name) VALUES(?)", (group,))
                        self.db.execute("INSERT OR IGNORE INTO shelf_sources VALUES(?,?)",
                                        (group, str(directory)))
                    for name in files:
                        path = directory / name
                        if path.suffix.lower() in CATALOG_FORMATS and path.is_file() and not path.is_symlink():
                            added += self._import_file(path, group)
        return added

    def assign(self, paths, shelf):
        with self.db:
            self.db.executemany(
                "UPDATE library_files SET shelf=?, volume_order=NULL WHERE path=? AND shelf<>?",
                ((shelf, str(p), shelf) for p in paths),
            )

    def set_state(self, paths, state):
        paths = tuple(paths)
        if state not in range(len(STATES)):
            raise ValueError("Estado de lectura desconocido.")
        with self.db:
            self.db.executemany(
                "UPDATE library_files SET read_state=? WHERE path=?",
                ((state, str(p)) for p in paths),
            )
            if state == 0:
                self.db.executemany(
                    "UPDATE recent SET page=0 WHERE path=? COLLATE NOCASE",
                    ((str(p),) for p in paths),
                )

    def bibliography(self, path):
        row = self.db.execute(
            f"SELECT {','.join(BIB_FIELDS)}, f.read_state, r.page FROM library_files f "
            "LEFT JOIN recent r ON f.path=r.path WHERE f.path=?",
            (str(path),),
        ).fetchone()
        if row is None:
            raise ValueError("Este archivo ya no está en la colección.")
        fields = dict(zip(BIB_FIELDS, row))
        state, index = row[-2:]
        return fields, state, index + 1 if state and index is not None else 0

    def save_bibliography(self, path, fields, state, page):
        validate_bibliography(fields)
        if (
            state not in range(len(STATES))
            or type(page) is not int
            or page < 0
            or (not state and page)
        ):
            raise ValueError("Revisa el estado de lectura y la página.")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            _, old_state, old_page = self.bibliography(path)
            assignments = ", ".join(f"{key}=?" for key in BIB_FIELDS)
            self.db.execute(
                f"UPDATE library_files SET {assignments}, metadata_checked=1, read_state=? WHERE path=?",
                (*(fields[key] for key in BIB_FIELDS), state, str(path)),
            )
            if page and page != old_page:
                self.db.execute(
                    "INSERT INTO recent(path,page,used) VALUES(?,?,NULL) "
                    "ON CONFLICT(path) DO UPDATE SET page=excluded.page",
                    (str(path), page - 1),
                )
            elif not page and (old_page or old_state != state and state == 0):
                self.db.execute(
                    "UPDATE recent SET page=0 WHERE path=? COLLATE NOCASE", (str(path),)
                )

    def display_name(self, path):
        row = self.db.execute(
            "SELECT title FROM library_files WHERE path=?", (str(path),)
        ).fetchone()
        return row[0] if row and row[0] else Path(path).name

    def series(self):
        return {name for name, in self.db.execute("SELECT name FROM shelves WHERE is_series=1")}

    def set_series(self, shelf, enabled):
        with self.db:
            self.db.execute("UPDATE shelves SET is_series=? WHERE name=?", (enabled, shelf))

    def volumes(self, shelf):
        rows = self.db.execute(
            "SELECT path,volume_order,title FROM library_files WHERE shelf=?", (shelf,)
        )
        books = [row for row in rows if Path(row[0]).suffix.lower() in FORMATS]
        return [row[0] for row in sorted(books, key=lambda r: volume_key(r[:2], r[2]))]

    def next_to_read(self):
        """El primer tomo pendiente después de uno completado, por serie reciente."""
        series = self.db.execute(
            "SELECT f.shelf FROM shelves s JOIN library_files f ON f.shelf=s.name "
            "WHERE s.is_series=1 GROUP BY f.shelf "
            "HAVING min(f.read_state)<2 AND max(f.read_state)=2 "
            "ORDER BY max(f.completed_at) DESC, f.shelf"
        )
        for shelf, in series:
            rows = self.db.execute(
                "SELECT path,volume_order,title,read_state FROM library_files WHERE shelf=?", (shelf,)
            )
            volumes = sorted((r for r in rows if Path(r[0]).suffix.lower() in FORMATS),
                             key=lambda r: volume_key(r[:2], r[2]))
            started = False
            for path, _, title, state in volumes:
                if state == 2:
                    started = True
                elif started:
                    return path, title or Path(path).stem, shelf
        return None

    def order_volumes(self, shelf, paths):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if len(set(paths)) != len(paths) or set(paths) != set(self.volumes(shelf)):
                raise ValueError("La serie cambió. Vuelve a abrir el orden de tomos.")
            self.db.executemany(
                "UPDATE library_files SET volume_order=? WHERE path=?", enumerate(paths)
            )

    def next_volume(self, path):
        row = self.db.execute(
            "SELECT f.shelf FROM library_files f JOIN shelves s ON s.name=f.shelf WHERE f.path=? AND s.is_series=1",
            (str(path),),
        ).fetchone()
        if row:
            volumes = self.volumes(row[0])
            for current, following in zip(volumes, volumes[1:]):
                if Path(current) == Path(path):
                    return following
        return None

    def relink(self, old, new):
        old, new = Path(old), Path(new).resolve(strict=True)
        if old.is_file() or not new.is_file() or new.suffix.lower() != old.suffix.lower():
            raise ValueError("Elige el archivo correspondiente con el mismo formato.")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if not self.db.execute(
                "SELECT 1 FROM library_files WHERE path=?", (str(old),)
            ).fetchone():
                raise ValueError("El acceso ya no está en la colección.")
            for table in ("library_files", "recent", "reading_modes", "bookmarks"):
                if self.db.execute(
                    f"SELECT 1 FROM {table} WHERE path=? COLLATE NOCASE", (str(new),)
                ).fetchone():
                    raise ValueError("La nueva ubicación ya tiene un acceso o datos de lectura.")
            self.finish(old, new)
        return str(new)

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
            if not path.is_absolute() or path.suffix.lower() not in CATALOG_FORMATS or not path.is_file():
                raise ValueError("No se encuentra el archivo original.")
            self._forget([path])
            # Roll back the library changes if the shell refuses to recycle the file.
            move_to_trash(path)

    def files(self):
        return self.db.execute(
            "SELECT path,shelf FROM library_files ORDER BY path COLLATE NOCASE"
        ).fetchall()

    def plan(self, shelf, destination, *, paths=None):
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

        pending = None if paths is None else {Path(p) for p in paths}
        directories = [directory(s) for s in folders if inside(s)] if pending is None else [dest]
        used = set(directories)
        used.update(
            Path(r[0])
            for r in self.db.execute(
                "SELECT path FROM library_files UNION SELECT path FROM recent UNION SELECT path FROM bookmarks UNION SELECT path FROM reading_modes"
            )
        )
        moves = []
        for path, group in self.files():
            src = Path(path)
            if pending is None:
                if not inside(group):
                    continue
                parent = directory(group)
            else:
                if src not in pending:
                    continue
                pending.remove(src)
                parent = dest
            if not src.is_file() or src.is_symlink() or src.suffix.lower() not in CATALOG_FORMATS:
                raise ValueError(f"No se puede mover: {src}")
            target = parent / src.name
            if target == src:
                continue
            number = 1
            while target in used or os.path.lexists(target):
                number += 1
                target = parent / f"{src.stem} ({number}){src.suffix}"
            used.add(target)
            moves.append((src, target))
        if pending:
            raise ValueError("La selección cambió. Vuelve a elegir los archivos.")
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

    def centralize(self, shelf, destination, preview, progress, *, paths=None):
        # Recheck after confirmation, including newly created files and changed grouping.
        if self.plan(shelf, destination, paths=paths) != preview:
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
