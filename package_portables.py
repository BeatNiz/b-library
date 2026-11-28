"""Empaqueta las ediciones Windows x64 sin los datos del perfil local."""

from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

EDITIONS = {
    "Astro Skull": "B-Library.exe",
    "Prisma": "B-Library-var.exe",
    "Puebla FC": "B-Library-Puebla.exe",
}


def package_portables():
    project = Path(__file__).resolve().parent
    dist = project / "dist"
    portable = dist / "B-Library Portable"
    internal = portable / "_internal"
    dependencies = sorted(path for path in internal.rglob("*") if path.is_file())
    executables = [portable / name for name in EDITIONS.values()]
    if not dependencies or not all(exe.is_file() for exe in executables):
        raise OSError("Compila primero las tres ediciones portables.")
    if any(path.resolve() != path for path in [*executables, *dependencies]):
        raise OSError("El paquete contiene enlaces a archivos fuera de la compilación.")
    with TemporaryDirectory(dir=dist, prefix=".portables-") as work:
        archives = []
        for edition, name in EDITIONS.items():
            folder = f"B-Library Portable - {edition}"
            staged = Path(work) / f"{folder}.zip"
            with ZipFile(staged, "w", ZIP_DEFLATED, compresslevel=6) as archive:
                archive.write(portable / name, f"{folder}/{name}")
                for path in dependencies:
                    archive.write(path, f"{folder}/{path.relative_to(portable).as_posix()}")
                archive.writestr(
                    f"{folder}/LEEME.txt",
                    f"B-Library · {edition}\r\nWindows x64\r\n\r\n"
                    f"Extrae la carpeta completa y abre {name}.\r\n"
                    "B-Library crea Datos junto al ejecutable para la biblioteca y los ajustes.\r\n",
                )
            with ZipFile(staged) as archive:
                if corrupt := archive.testzip():
                    raise ValueError(f"No se pudo verificar {staged.name}: {corrupt}")
            archives.append(staged)
        for staged in archives:
            target = dist / staged.name
            staged.replace(target)
            print(target)


if __name__ == "__main__":
    package_portables()
