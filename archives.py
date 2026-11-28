"""Extract regular ZIP, RAR and 7Z members into a new directory."""

import os
from pathlib import Path
import shutil
import stat
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ARCHIVE_FORMATS = {".zip", ".rar", ".7z"}


def member_path(name):
    parts = name.replace("\\", "/").rstrip("/").split("/")
    if any(not part or part in (".", "..") or os.path.isreserved(part) for part in parts):
        raise ValueError(f"Nombre de archivo no permitido: {name}")
    return Path(*parts)


def check_members(entries, free):
    locations = set()
    total = 0
    for name, directory, regular, size in entries:
        path = member_path(name)
        if not (regular or directory) or path in locations:
            raise ValueError(f"El archivo contiene una entrada especial o repetida: {name}")
        locations.add(path)
        total += size
    if total > free:
        raise ValueError("No hay suficiente espacio en la carpeta de destino.")


def unpack_streams(archive, members, entries, destination, free):
    check_members(entries, free)
    for member, (name, directory, _, _) in zip(members, entries):
        path = destination / member_path(name)
        if directory:
            path.mkdir(parents=True, exist_ok=True)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(member) as source, path.open("xb") as output:
            while chunk := source.read(1024 * 1024):
                free -= len(chunk)
                if free < 0:
                    raise ValueError("No hay suficiente espacio en la carpeta de destino.")
                output.write(chunk)


def unpack(archive_path, destination, free):
    suffix = archive_path.suffix.lower()
    if suffix == ".zip":
        with ZipFile(archive_path) as archive:
            members = archive.infolist()
            entries = [
                (member.filename,
                 member.is_dir() and stat.S_IFMT(member.external_attr >> 16) in (0, stat.S_IFDIR),
                 stat.S_IFMT(member.external_attr >> 16) in (0, stat.S_IFREG),
                 member.file_size)
                for member in members
            ]
            unpack_streams(archive, members, entries, destination, free)
    elif suffix == ".rar":
        import rarfile
        from books import find_unrar

        if tool := find_unrar():
            rarfile.UNRAR_TOOL = tool
        with rarfile.RarFile(archive_path) as archive:
            members = archive.infolist()
            entries = [
                (member.filename, member.is_dir() and not member.file_redir,
                 member.is_file() and not member.file_redir, member.file_size)
                for member in members
            ]
            unpack_streams(archive, members, entries, destination, free)
    else:
        from py7zr import SevenZipFile

        with SevenZipFile(archive_path, max_extract_size=free) as archive:
            check_members(
                ((m.filename, m.is_directory, m.is_file, m.uncompressed or 0) for m in archive.list()),
                free,
            )
            archive.extractall(destination)


def extract_archive(source, destination):
    source, destination = Path(source), Path(destination).resolve(strict=True)
    if source.suffix.lower() not in ARCHIVE_FORMATS:
        raise ValueError("Elige un archivo ZIP, RAR o 7Z.")
    free = shutil.disk_usage(destination).free
    name = source.stem or "Extraído"
    with TemporaryDirectory(prefix=".b-library-", dir=destination) as temp:
        staging = Path(temp) / "contenido"
        staging.mkdir()
        unpack(source, staging, free)
        suffix = 1
        target = destination / name
        while os.path.lexists(target):
            suffix += 1
            target = destination / f"{name} ({suffix})"
        staging.rename(target)
    return target
