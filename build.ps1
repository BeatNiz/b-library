param([string]$Unrar = "$env:ProgramFiles\WinRAR\UnRAR.exe", [switch]$PinkFloyd, [switch]$Portable, [switch]$ShareZips)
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
    $name = 'B-Library'
    $entry = 'reader.py'
    $icon = 'assets/reader.ico'
    $versionFile = 'windows-version.txt'
    if ($PinkFloyd -or $Portable -or $ShareZips) {
        $name = 'B-Library Pink Floyd'
        $entry = 'pink_floyd_reader.py'
        $icon = 'assets/pink-floyd/prism.ico'
        $versionFile = 'build/pink-floyd-version.txt'
        [void][IO.Directory]::CreateDirectory((Join-Path $PSScriptRoot 'build'))
        $metadata = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'windows-version.txt'))
        $metadata = $metadata.Replace('"B-Library"', '"B-Library Pink Floyd"').Replace('"B-Library.exe"', '"B-Library Pink Floyd.exe"')
        [IO.File]::WriteAllText((Join-Path $PSScriptRoot $versionFile), $metadata, [Text.UTF8Encoding]::new($false))
    }
    if ($Portable -or $ShareZips) {
        $env:B_LIBRARY_UNRAR = (Resolve-Path -LiteralPath $Unrar).Path
        & $python -m PyInstaller --workpath build/portable-work --distpath build/portable-stage --noconfirm portable.spec
        if ($LASTEXITCODE) { throw 'Fallo al compilar la edición portable.' }
        & $python publish_portable.py
        if ($LASTEXITCODE) { throw 'Fallo al publicar la edición portable.' }
        if ($ShareZips) {
            & $python package_portables.py
            if ($LASTEXITCODE) { throw 'Fallo al empaquetar las ediciones portables.' }
        }
        return
    }
    & $python -m PyInstaller --workpath build/qt --noconfirm --onefile --windowed --name $name --icon $icon --version-file $versionFile --add-data 'assets;assets' --exclude-module tkinter --exclude-module PyQt6 --exclude-module PyQt5 --collect-all pypdfium2_raw --add-binary "$Unrar;." $entry
    if ($LASTEXITCODE) { throw 'Fallo al compilar B-Library.' }
} finally {
    $env:Path = $originalPath
    Pop-Location
}
