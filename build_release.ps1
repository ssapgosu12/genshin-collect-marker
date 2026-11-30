param(
    [string]$PythonPath,
    [switch]$Portable,
    [string]$CertificateThumbprint,
    [switch]$LocalMachineCertificate,
    [string]$TimestampUrl = 'http://timestamp.digicert.com'
)
$ErrorActionPreference = 'Stop'
if ($CertificateThumbprint) {
    if ($CertificateThumbprint -notmatch '^[0-9A-Fa-f]{40}$') {
        throw 'CertificateThumbprint must be a 40-character hexadecimal thumbprint.'
    }
    $certificateStore = if ($LocalMachineCertificate) { 'LocalMachine' } else { 'CurrentUser' }
    $certificate = Get-Item "Cert:\$certificateStore\My\$CertificateThumbprint"
    if (-not $certificate.HasPrivateKey -or $certificate.NotAfter -le (Get-Date)) {
        throw 'The signing certificate needs an accessible private key and must not be expired.'
    }
    if ('1.3.6.1.5.5.7.3.3' -notin $certificate.EnhancedKeyUsageList.ObjectId.Value) {
        throw 'The selected certificate does not permit code signing.'
    }
    $signTool = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x64\signtool.exe" |
        Sort-Object FullName -Descending | Select-Object -First 1 -ExpandProperty FullName
    if (-not $signTool) { throw 'Install the Windows SDK SignTool before building a release.' }
}
$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $projectRoot
$python = if ($PythonPath) { $PythonPath } else { Join-Path $projectRoot '.venv\Scripts\python.exe' }
$packageName = 'GenshinCollectMarker-portable'
if (-not $Portable) {
    & $python -m PyInstaller --noconfirm --onedir --windowed --uac-admin --name GenshinCollectMarker --collect-all playwright --collect-data tzdata capture_app.py
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed' }
    & $python package_assets.py
    $packageName = 'GenshinCollectMarker'
} else {
    & $python package_assets.py --portable
}
if ($LASTEXITCODE -ne 0) { throw 'Asset packaging failed' }
if ($CertificateThumbprint) {
    $signOptions = @('/sha1', $CertificateThumbprint, '/s', 'My', '/fd', 'SHA256', '/tr', $TimestampUrl, '/td', 'SHA256')
    if ($LocalMachineCertificate) { $signOptions += '/sm' }
    $ownedExecutables = @(
        'build-work\capture-hdr.exe',
        'upstream-genshin-overlay\build\Release\genshin-overlay.exe'
    )
    if (-not $Portable) { $ownedExecutables += 'GenshinCollectMarker.exe' }
    foreach ($relative in $ownedExecutables) {
        $executable = Join-Path $projectRoot "dist\$packageName\$relative"
        & $signTool sign @signOptions $executable
        if ($LASTEXITCODE -ne 0) { throw "Signing failed: $relative" }
        & $signTool verify /pa /all /tw $executable
        if ($LASTEXITCODE -ne 0) { throw "Signature or timestamp verification failed: $relative" }
    }
}
