param([string]$Unrar = "$env:ProgramFiles\WinRAR\UnRAR.exe")
$ErrorActionPreference = 'Stop'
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
    & $python -m PyInstaller --noconfirm --onefile --windowed --name B-Reader --icon assets/reader.ico --add-data 'assets;assets' --collect-all tkinterdnd2 --collect-all pypdfium2_raw --add-binary "$Unrar;." reader.py
    if ($LASTEXITCODE) { throw 'Fallo al compilar B-Reader.' }
} finally {
    Pop-Location
}
