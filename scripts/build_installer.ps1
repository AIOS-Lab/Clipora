param(
    [string]$OutputRoot = '',
    [string]$InstallerName = 'Clipora-Setup.exe',
    [string]$Python = '',
    [string]$Compiler = ''
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
if (-not $Python) { $Python = & py -3.14 -c 'import sys;print(sys.executable)' }
$version = & $Python (Join-Path $PSScriptRoot 'release_version.py')
if ($LASTEXITCODE -ne 0 -or -not $version) { throw 'Missing version.' }
if (-not $OutputRoot) { $OutputRoot = Join-Path $repoRoot "dist/Clipora-$version" }
$OutputRoot = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputRoot)
if ($InstallerName -notmatch '^[a-zA-Z0-9_.-]+\.exe$') { throw 'Expected an EXE filename.' }
if ((Test-Path -LiteralPath $OutputRoot) -and (Get-ChildItem -LiteralPath $OutputRoot -Force)) {
    throw 'Release directory must be empty.'
}
if (-not $Compiler) {
    $Compiler = @(
        (Join-Path $env:LOCALAPPDATA 'Programs/Inno Setup 6/ISCC.exe'),
        (Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6/ISCC.exe'),
        (Get-Command ISCC.exe -ErrorAction SilentlyContinue).Source
    ) | Where-Object { $_ -and (Test-Path -LiteralPath $_ -PathType Leaf) } | Select-Object -First 1
}
if (-not $Compiler) { throw 'Inno Setup 6 required. Specify -Compiler with the path to ISCC.exe.' }
$build = Join-Path $repoRoot ('.installer_build/' + [guid]::NewGuid().ToString('N'))
& (Join-Path $PSScriptRoot 'build_portable.ps1') -OutputRoot $build -ReleaseDirName portable -Python $Python
$folder = Join-Path $build 'portable'
$binary = Join-Path $folder 'Clipora.exe'
$baseName = [IO.Path]::GetFileNameWithoutExtension($InstallerName)
$fileVersion = (Get-Item -LiteralPath $binary).VersionInfo.FileVersion
if ((Get-Item -LiteralPath $binary).VersionInfo.ProductVersion -ne $version) { throw 'Version mismatch.' }
& $Compiler '/Qp' "/DReleaseVersion=$version" "/DFileVersion=$fileVersion" "/DAppBinary=$binary" "/O$build" "/F$baseName" (Join-Path $PSScriptRoot 'clipora.iss')
if ($LASTEXITCODE -ne 0) { throw 'Inno Setup failed.' }
& $Python (Join-Path $PSScriptRoot 'package_release.py') $folder (Join-Path $build $InstallerName)
if ($LASTEXITCODE -ne 0) { throw 'Release packaging failed.' }
New-Item -ItemType Directory -Force -Path $OutputRoot | Out-Null
foreach ($file in @($InstallerName, 'Clipora-Portable.zip', 'SHA256SUMS.txt')) {
    [IO.File]::Copy((Join-Path $build $file), (Join-Path $OutputRoot $file), $false)
}
Get-ChildItem -LiteralPath $OutputRoot | Select-Object FullName, Length
