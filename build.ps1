param([string]$Unrar = "$env:ProgramFiles\WinRAR\UnRAR.exe")
$ErrorActionPreference = 'Stop'
$originalPath = $env:Path
Push-Location $PSScriptRoot
try {
    if (!(Test-Path -LiteralPath $Unrar -PathType Leaf)) {
        throw 'Indica la ruta de UnRAR.exe con -Unrar.'
    }
    if (!(Test-Path '.venv\Scripts\python.exe')) {
        python -m venv .venv
        if ($LASTEXITCODE) { throw 'No se pudo crear el entorno Python.' }
    }
    $python = '.\.venv\Scripts\python.exe'
    & $python -m pip install -r requirements.txt
    if ($LASTEXITCODE) { throw 'Fallo al instalar las dependencias.' }
    # Limit native dependency discovery to this environment and Windows.
    $env:Path = "$(Resolve-Path '.venv\Scripts');$env:SystemRoot\System32;$env:SystemRoot"
    & $python -m PyInstaller --workpath build/qt --noconfirm --onefile --windowed --name B-Library --icon assets/reader.ico --version-file windows-version.txt --add-data 'assets;assets' --exclude-module tkinter --exclude-module PyQt6 --exclude-module PyQt5 --collect-all pypdfium2_raw --add-binary "$Unrar;." reader.py
    if ($LASTEXITCODE) { throw 'Fallo al compilar B-Library.' }
} finally {
    $env:Path = $originalPath
    Pop-Location
}
