"""Empaqueta las ediciones Windows x64 sin los datos del perfil local."""

from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

def package_portables():
    project = Path(__file__).resolve().parent
    dist = project / "dist"
    portable = dist / "B-Library Portable"
    internal = portable / "_internal"
    dependencies = sorted(path for path in internal.rglob("*") if path.is_file())
    name = "B-Library.exe"
    if not dependencies or not (portable / name).is_file():
        raise OSError("Compila primero el portable.")
    if any(path.resolve() != path for path in [portable / name, *dependencies]):
        raise OSError("El paquete contiene enlaces fuera de la compilación.")
    with TemporaryDirectory(dir=dist, prefix=".portables-") as work:
        folder = portable.name
        staged = Path(work) / f"{folder}.zip"
        with ZipFile(staged, "w", ZIP_DEFLATED, compresslevel=6) as archive:
            archive.write(portable / name, f"{folder}/{name}")
            for path in dependencies:
                archive.write(path, f"{folder}/{path.relative_to(portable).as_posix()}")
            archive.writestr(
                f"{folder}/LEEME.txt",
                f"B-Library · Todos los temas\r\nWindows x64\r\n\r\n"
                f"Extrae la carpeta completa y abre {name}.\r\n"
                "B-Library crea Datos junto al ejecutable para la biblioteca y los ajustes.\r\n",
            )
        with ZipFile(staged) as archive:
            if corrupt := archive.testzip():
                raise ValueError(f"No se pudo verificar {staged.name}: {corrupt}")
        target = dist / staged.name
        staged.replace(target)
        print(target)


if __name__ == "__main__":
    package_portables()
