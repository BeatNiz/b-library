"""Portable, versioned library metadata. Restoring never changes book files."""

import json
import os
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import NamedTemporaryFile

from catalog import WORK_TYPES, STATES, BIB_FIELDS, CATALOG_FORMATS, completion_text, folder_name, validate_bibliography

COLUMNS = {
    "shelves": "name,is_series,favorite,is_read,completed_at",
    "library_files": "path,shelf,favorite,read_state,volume_order,"
    + ",".join(BIB_FIELDS)
    + ",completed_at",
    "recent": "path,page,used",
    "reading_modes": "path,manga,spread",
    "smart_collections": "name,query,work_type,format,state,favorite,series_title,authors,publisher",
    "bookmarks": "path,page,name,tags",
}


def check_idle(db):
    if db.execute("SELECT 1 FROM library_moves LIMIT 1").fetchone():
        raise ValueError("Resuelve la centralización pendiente antes de continuar.")


def export_library(db, destination):
    destination = Path(destination)
    if destination.suffix.lower() != ".blibrary":
        raise ValueError("Guarda la copia con la extensión .blibrary.")
    with db:
        db.execute("BEGIN")
        check_idle(db)
        tables = {
            table: db.execute(f"SELECT {cols} FROM {table} ORDER BY rowid").fetchall()
            for table, cols in COLUMNS.items()
        }
    tmp = NamedTemporaryFile(mode="w", dir=destination.parent, encoding="utf8", delete=False)
    try:
        with tmp:
            json.dump(
                {"format": "B-Library", "version": 6, "tables": tables}, tmp, ensure_ascii=False
            )
        os.replace(tmp.name, destination)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def read_backup(source):
    with Path(source).open(encoding="utf8") as stream:
        data = json.load(stream)
    if (
        not isinstance(data, dict)
        or data.get("format") != "B-Library"
        or data.get("version") not in (1, 2, 3, 4, 5, 6)
    ):
        raise ValueError("Selecciona una copia de B-Library compatible.")
    tables = data.get("tables")
    if isinstance(tables, dict) and data["version"] < 5:
        tables.setdefault("smart_collections", [])
    if not isinstance(tables, dict) or set(tables) != set(COLUMNS):
        raise ValueError("La copia está incompleta.")
    for table, cols in COLUMNS.items():
        columns = cols.split(",")
        if not isinstance(tables[table], list):
            raise ValueError("La copia contiene una tabla inválida.")
        for row in tables[table]:
            if table == "smart_collections" and data["version"] <= 5 and isinstance(row, list) and len(row) == 6:
                row.extend(["", "", ""])
            if table == "shelves" and data["version"] < 3:
                if not isinstance(row, list) or len(row) != 2:
                    raise ValueError("La copia contiene una carpeta inválida.")
                row.extend([0, 0])
            if table == "library_files" and data["version"] == 1:
                if not isinstance(row, list) or len(row) != 5:
                    raise ValueError("La copia contiene una ficha antigua inválida.")
                row.extend([""] * len(BIB_FIELDS))
            if table in ("shelves", "library_files") and data["version"] < 4:
                if not isinstance(row, list) or len(row) != len(columns) - 1:
                    raise ValueError("La copia contiene una fila antigua inválida.")
                row.append(None)
            if not isinstance(row, list) or len(row) != len(columns):
                raise ValueError("La copia contiene una fila inválida.")
            if table == "smart_collections":
                name, query, kind, fmt, state, favorite, *criteria = row
                if (any(not isinstance(v, str) or "\0" in v for v in row[:4] + criteria)
                    or not name.strip() or kind not in WORK_TYPES
                    or (fmt and fmt not in CATALOG_FORMATS)
                    or type(state) is not int or state not in range(-1, len(STATES))
                    or type(favorite) is not int or favorite not in (0, 1)):
                    raise ValueError("La copia contiene una colección inteligente inválida.")
                continue
            if table == "library_files":
                validate_bibliography(dict(zip(BIB_FIELDS, row[5:])))
            if table in ("shelves", "library_files") and row[-1] is not None:
                required_state = 1 if table == "shelves" else 2
                if row[3] != required_state or type(row[-1]) is not int or row[-1] < 0:
                    raise ValueError("La fecha de finalización es inválida.")
                try:
                    completion_text(row[-1])
                except (OverflowError, OSError, ValueError) as exc:
                    raise ValueError("La fecha de finalización es inválida.") from exc
            for key, value in zip(columns, row):
                if key in BIB_FIELDS:
                    continue
                if key in {"path", "name", "tags", "shelf"}:
                    if not isinstance(value, str) or "\0" in value:
                        raise ValueError("La copia contiene texto inválido.")
                elif value is None and key in {"used", "volume_order", "completed_at"}:
                    continue
                elif type(value) is not int or not 0 <= value <= 2**63 - 1:
                    raise ValueError("La copia contiene un valor numérico inválido.")
                elif key in {
                    "manga",
                    "spread",
                    "favorite",
                    "is_series",
                    "is_read",
                    "read_state",
                } and value > (2 if key == "read_state" else 1):
                    raise ValueError("La copia contiene un estado inválido.")
                if key == "path":
                    path = Path(value)
                    if (
                        not path.is_absolute()
                        or path.suffix.lower() not in CATALOG_FORMATS
                        or ".." in path.parts
                        or any(os.path.isreserved(part) for part in path.parts[1:])
                    ):
                        raise ValueError("La copia contiene una ruta de libro inválida.")
    shelves = {row[0] for row in tables["shelves"]}
    for shelf in shelves:
        if any(folder_name(p) != p for p in shelf.split("/")) or (
            "/" in shelf and shelf.rpartition("/")[0] not in shelves
        ):
            raise ValueError("La estructura de carpetas es inválida.")
    if any(row[1] and row[1] not in shelves for row in tables["library_files"]):
        raise ValueError("Hay accesos en carpetas desconocidas.")
    return tables


def match_locations(tables, root):
    """Only auto-link a unique filename on both sides; keep ambiguous paths for manual repair."""
    paths = {Path(row[0]) for table in COLUMNS if COLUMNS[table].startswith("path,") for row in tables[table]}
    missing = {p for p in paths if not p.is_file()}
    counts = Counter(p.name.casefold() for p in paths)
    candidates = defaultdict(list)
    for directory, dirs, files in Path(root).walk():
        dirs[:] = [
            d
            for d in dirs
            if not (directory / d).is_symlink() and not (directory / d).is_junction()
        ]
        for name in files:
            path = directory / name
            if (
                counts[name.casefold()] == 1
                and path not in paths
                and path.is_file()
                and not path.is_symlink()
            ):
                candidates[name.casefold()].append(path)
    return {
        path: found[0] for path in missing if len(found := candidates[path.name.casefold()]) == 1
    }


def restore_library(db, tables, locations):
    with db:
        db.execute("BEGIN IMMEDIATE")
        check_idle(db)
        for table, cols in COLUMNS.items():
            db.execute(f"DELETE FROM {table}")
            rows = tables[table]
            if locations and cols.startswith("path,"):
                rows = ((str(locations.get(Path(path), path)), *rest) for path, *rest in rows)
            placeholders = ",".join("?" for _ in cols.split(","))
            db.executemany(f"INSERT INTO {table}({cols}) VALUES({placeholders})", rows)
        db.execute("UPDATE library_files SET metadata_checked=1")
