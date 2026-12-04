from pathlib import Path
import os
from PyInstaller.utils.hooks import collect_all

project = Path(SPECPATH)
datas, binaries, hidden = collect_all("pypdfium2_raw")
analysis = Analysis(
    ["reader.py"],
    binaries=[*binaries, (os.environ["B_LIBRARY_UNRAR"], ".")],
    datas=[*datas, ("assets", "assets")],
    hiddenimports=hidden,
    excludes=["tkinter", "PyQt6", "PyQt5"],
)
pyz = PYZ(analysis.pure)
app = EXE(pyz, analysis.scripts, [], exclude_binaries=True, name="B-Library",
          console=False, icon=str(project / "assets/reader.ico"),
          version=str(project / "windows-version.txt"))
COLLECT(app, analysis.binaries, analysis.datas, name="B-Library Portable")
