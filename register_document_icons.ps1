param([string]$PortableDirectory = (Join-Path $PSScriptRoot 'dist/B-Library Portable'))

$ErrorActionPreference = 'Stop'
$portable = (Resolve-Path -LiteralPath $PortableDirectory).Path
$editions = @(
    @{ Id = 'Astro'; Name = 'B-Library'; Exe = 'B-Library.exe'; Assets = '_internal/assets' }
)
$types = @(
    @{ Id = 'Comic'; Name = 'Archivo de historieta'; Icon = 'document-icon.ico'; Extensions = @('.cbr', '.cbz', '.cb7', '.cbt') },
    @{ Id = 'Ebook'; Name = 'Libro electrónico'; Icon = 'document-icon.ico'; Extensions = @('.epub', '.fb2', '.txt') },
    @{ Id = 'PDF'; Name = 'Documento PDF'; Icon = 'pdf-icon.ico'; Extensions = @('.pdf') }
)
foreach ($edition in $editions) {
    foreach ($file in @($edition.Exe, "$($edition.Assets)/document-icon.ico", "$($edition.Assets)/pdf-icon.ico")) {
        if (!(Test-Path -LiteralPath (Join-Path $portable $file) -PathType Leaf)) {
            throw "Falta $file en $portable"
        }
    }
}

function Set-RegistryValue($Key, $Name, $Value, $Kind = [Microsoft.Win32.RegistryValueKind]::String) {
    $subkey = [Microsoft.Win32.Registry]::CurrentUser.CreateSubKey($Key)
    try { $subkey.SetValue($Name, $Value, $Kind) }
    finally { $subkey.Dispose() }
}

foreach ($edition in $editions) {
    $exe = Join-Path $portable $edition.Exe
    $application = "BeatNiz.BLibrary.$($edition.Id)"
    $capabilities = "Software\BeatNiz\BLibrary\$($edition.Id)\Capabilities"
    Set-RegistryValue $capabilities 'ApplicationName' $edition.Name
    Set-RegistryValue $capabilities 'ApplicationDescription' 'Abre libros electrónicos, cómics y documentos PDF.'
    Set-RegistryValue $capabilities 'ApplicationIcon' ('"{0}",0' -f $exe)
    foreach ($type in $types) {
        $progId = "$application.$($type.Id)"
        $class = "Software\Classes\$progId"
        $icon = Join-Path (Join-Path $portable $edition.Assets) $type.Icon
        Set-RegistryValue $class '' $type.Name
        Set-RegistryValue "$class\Application" 'ApplicationName' $edition.Name
        Set-RegistryValue "$class\DefaultIcon" '' ('"{0}",0' -f $icon)
        Set-RegistryValue "$class\shell\open\command" '' ('"{0}" "%1"' -f $exe)
        foreach ($extension in $type.Extensions) {
            Set-RegistryValue "$capabilities\FileAssociations" $extension $progId
            Set-RegistryValue "Software\Classes\$extension\OpenWithProgids" $progId ([byte[]]@()) None
        }
    }
    Set-RegistryValue 'Software\RegisteredApplications' $edition.Name $capabilities
}

Add-Type -Namespace BLibrary -Name Shell -MemberDefinition @'
[System.Runtime.InteropServices.DllImport("shell32.dll")]
public static extern void SHChangeNotify(int eventId, uint flags,
    System.IntPtr first, System.IntPtr second);
'@
[BLibrary.Shell]::SHChangeNotify(0x08000000, 0x1000, [IntPtr]::Zero, [IntPtr]::Zero)
