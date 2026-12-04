"""Publica únicamente los componentes compilados. Datos y libros son del usuario."""

import shutil
from pathlib import Path
from tempfile import mkdtemp

from authorship import verify_executable_credit


def publish():
    project = Path(__file__).resolve().parent
    build = project / "build"
    staged = build / "portable-stage" / "B-Library Portable"
    release = project / "dist" / staged.name
    parts = ("B-Library.exe", "_internal")
    for base in (staged, release):
        if base.resolve() != base or any((base / part).resolve() != base / part for part in parts):
            raise OSError(f"La carpeta de publicación contiene un enlace: {base}")
    if not (staged / "_internal" / "UnRAR.exe").is_file():
        raise OSError("Faltan las dependencias portables.")
    for exe in parts[:-1]:
        verify_executable_credit(staged / exe)
    release.mkdir(parents=True, exist_ok=True)
    backup = Path(mkdtemp(prefix="portable-old-", dir=build))
    installed = []
    try:
        for legacy in ("B-Library-var.exe", "B-Library-Puebla.exe"):
            old = release / legacy
            if old.is_file():
                old.rename(backup / legacy)
        for part in parts:
            target = release / part
            if target.exists():
                target.rename(backup / part)
            (staged / part).rename(target)
            installed.append(part)
    except BaseException:
        for part in reversed(installed):
            (release / part).rename(staged / part)
        for old in backup.iterdir():
            old.rename(release / old.name)
        backup.rmdir()
        raise
    if backup.resolve().parent == build:
        shutil.rmtree(backup)
    print(release)


if __name__ == "__main__":
    publish()
