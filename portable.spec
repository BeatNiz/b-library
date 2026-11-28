from pathlib import Path
import os
from PyInstaller.utils.hooks import collect_all

project = Path(SPECPATH)
datas, binaries, hidden = collect_all("pypdfium2_raw")
analysis = Analysis(
    ["pink_floyd_reader.py"],
    binaries=[*binaries, (os.environ["B_LIBRARY_UNRAR"], ".")],
    datas=[*datas, ("assets", "assets")],
    hiddenimports=hidden,
    excludes=["tkinter", "PyQt6", "PyQt5"],
)
pyz = PYZ(analysis.pure)
# Los lanzadores usan los mismos hooks de Qt y comparten una copia de las DLL.
hooks = [script for script in analysis.scripts if script[0] != "pink_floyd_reader"]
assert len(hooks) == len(analysis.scripts) - 1

def launcher(name, scripts, icon, version):
    return EXE(pyz, scripts, [], exclude_binaries=True, name=name,
               console=False, icon=str(project / icon), version=str(project / version))

astro = launcher("B-Library", [*hooks, ("reader", str(project / "reader.py"), "PYSOURCE")],
                 "assets/reader.ico", "windows-version.txt")
prism = launcher("B-Library-var", analysis.scripts, "assets/pink-floyd/prism.ico",
                 "build/pink-floyd-version.txt")
puebla_version = project / "build/puebla-version.txt"
metadata = (project / "windows-version.txt").read_text(encoding="utf-8")
puebla_version.write_text(
    metadata.replace('"B-Library"', '"B-Library Puebla FC"')
    .replace('"B-Library.exe"', '"B-Library-Puebla.exe"'),
    encoding="utf-8",
)
puebla = launcher("B-Library-Puebla", [*hooks, ("puebla_reader", str(project / "puebla_reader.py"), "PYSOURCE")],
                  "assets/puebla/crest.ico", "build/puebla-version.txt")
COLLECT(astro, prism, puebla, analysis.binaries, analysis.datas, name="B-Library Portable")
