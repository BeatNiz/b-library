"""Renderiza portadas fuera del proceso de la interfaz."""

from base64 import b64encode
from contextlib import closing
from io import BytesIO
import json
from pathlib import Path
import sqlite3
import sys


def cover_key(path):
    info = path.stat()
    return str(path), info.st_size, info.st_mtime_ns


def render_cover(path, page=None):
    from books import Book

    with closing(Book(path)) as book:
        if page is None:
            image = book.cover()
        else:
            from PIL import ImageOps
            if not 0 <= page < book.count:
                raise ValueError("Página fuera de rango.")
            image = ImageOps.fit(book.render(page, 240, 300, False, 1), (144, 96), centering=(.5, .35))
        with BytesIO() as stream:
            image.convert("RGB").save(stream, "JPEG", quality=85)
            return stream.getvalue()


def cached_cover(cache, path, page=None):
    fingerprint = cover_key(path)
    # NUL cannot appear in a filename, keeping page previews distinct from covers.
    key = fingerprint if page is None else (f"{path}\0{page}", *fingerprint[1:])
    if cache is not None:
        try:
            row = cache.execute(
                "SELECT image FROM covers WHERE path=? AND size=? AND mtime=? AND version=1", key
            ).fetchone()
            if row:
                with cache:
                    cache.execute("UPDATE covers SET used=unixepoch() WHERE path=?", key[:1])
                return row[0]
        except sqlite3.Error:
            pass
    image = render_cover(path, page)
    if cache is not None and cover_key(path) == fingerprint:
        try:
            with cache:
                cache.execute("INSERT OR REPLACE INTO covers VALUES(?,?,?,1,unixepoch(),?)", (*key, image))
                cache.execute(
                    "DELETE FROM covers WHERE path IN "
                    "(SELECT path FROM covers ORDER BY used DESC, rowid DESC LIMIT -1 OFFSET 1600)"
                )
        except sqlite3.Error:
            pass
    return image


def binary_stream(stream, handle_id, mode):
    if stream is not None:
        return stream.buffer
    # PyInstaller's Windows GUI bootloader can leave sys.std* unset even
    # when QProcess supplied inherited pipe handles.
    import ctypes
    import msvcrt
    import os

    get_handle = ctypes.windll.kernel32.GetStdHandle
    get_handle.restype = ctypes.c_void_p
    handle = get_handle(handle_id)
    if handle in (None, ctypes.c_void_p(-1).value):
        raise OSError("No se pudo abrir el canal de portadas.")
    return os.fdopen(msvcrt.open_osfhandle(handle, os.O_BINARY), mode)


def run(cache_path):
    source = binary_stream(sys.stdin, -10, "rb")
    output = binary_stream(sys.stdout, -11, "wb")
    cache = None
    try:
        cache = sqlite3.connect(cache_path, timeout=0.1)
        cache.execute(
            "CREATE TABLE IF NOT EXISTS covers(path TEXT PRIMARY KEY,size INTEGER,mtime INTEGER,"
            "version INTEGER,used INTEGER,image BLOB)"
        )
    except sqlite3.Error:
        if cache is not None:
            cache.close()
        cache = None
    try:
        for line in source:
            try:
                request = json.loads(line)
                path, page = request if isinstance(request, list) else (request, None)
                data = cached_cover(cache, Path(path), page)
                result = ["ok", b64encode(data).decode("ascii")]
            except (FileNotFoundError, NotADirectoryError):
                result = ["missing", ""]
            except Exception:
                result = ["error", ""]
            output.write(json.dumps(result).encode("ascii") + b"\n")
            output.flush()
    finally:
        if cache is not None:
            cache.close()
    return 0


if __name__ == "__main__":
    sys.exit(run(sys.argv[1]))
