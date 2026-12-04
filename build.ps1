param([string]$Unrar = "$env:ProgramFiles\WinRAR\UnRAR.exe", [switch]$Portable, [switch]$ShareZips)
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
    $env:B_LIBRARY_UNRAR = (Resolve-Path -LiteralPath $Unrar).Path
    & $python -m PyInstaller --workpath build/portable-work --distpath build/portable-stage --noconfirm portable.spec
    if ($LASTEXITCODE) { throw 'Fallo al compilar la edición portable.' }
    & $python publish_portable.py
    if ($LASTEXITCODE) { throw 'Fallo al publicar la edición portable.' }
    if ($ShareZips) {
        & $python package_portables.py
        if ($LASTEXITCODE) { throw 'Fallo al empaquetar las ediciones portables.' }
    }
} finally {
    $env:Path = $originalPath
    Pop-Location
}
