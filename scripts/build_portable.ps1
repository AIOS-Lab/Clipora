param(
    [string]$OutputRoot = '',
    [string]$ReleaseDirName = 'portable_release',
    [string]$HistoryRoot = '',
    [string]$LegacyDatabase = '',
    [string]$Python = ''
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
if (-not $OutputRoot) { $OutputRoot = Join-Path $repoRoot 'dist' }
$releaseDir = Join-Path $OutputRoot $ReleaseDirName
$dataDir = Join-Path $releaseDir 'data'
function Assert-CleanPublicOutput {
    if (-not $HistoryRoot -and (Test-Path -LiteralPath $releaseDir) -and (Get-ChildItem -LiteralPath $releaseDir -Force)) {
        throw 'Public build requires an empty directory. Choose a new ReleaseDirName.'
    }
}
Assert-CleanPublicOutput
if ($HistoryRoot -and (Test-Path -LiteralPath $dataDir) -and (Get-ChildItem -LiteralPath $dataDir -Force)) {
    throw 'Existing history: choose an empty release directory.'
}
if ($LegacyDatabase -and -not $HistoryRoot) { throw 'LegacyDatabase requires HistoryRoot.' }
if (-not $Python) { $Python = & py -3.14 -c 'import sys;print(sys.executable)' }
if (-not $Python -or -not (Test-Path -LiteralPath $Python)) { throw 'Python 3.14 is required.' }
$engine = Join-Path $repoRoot '.portable_build/recording'
$buildRoot = Join-Path $repoRoot '.portable_build/packaging'
$distDir = Join-Path $buildRoot 'dist'
$workDir = Join-Path $buildRoot 'build'
$entry = Join-Path $repoRoot 'src/main.py'
$exeName = 'Clipora'
New-Item -ItemType Directory -Force -Path $buildRoot | Out-Null
$versionFile = Join-Path $buildRoot 'version.txt'
& $Python (Join-Path $PSScriptRoot 'release_version.py') $versionFile
if ($LASTEXITCODE -ne 0) { throw 'Invalid release version.' }
$arrow = Join-Path $repoRoot 'src/ui/chevron*.svg'
$extra = @('--icon', (Join-Path $repoRoot 'assets/clipora.ico'), '--version-file', $versionFile, '--add-data', "$arrow;ui")
foreach ($name in @('RecorderHost.exe','NAudio.Core.dll','NAudio.Wasapi.dll','NAudio-LICENSE.txt')) {
    $file = Join-Path $engine $name
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw "Missing recording component: $file" }
    $extra += @('--add-data', "$file;recording-engine")
}
New-Item -ItemType Directory -Force -Path $distDir, $workDir | Out-Null
& $Python -m PyInstaller --noconfirm --windowed --onefile --name $exeName `
    --distpath $distDir --workpath $workDir --specpath $buildRoot @extra $entry
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed. Release not updated.' }
$binary = Join-Path $distDir "$exeName.exe"
if (-not (Test-Path -LiteralPath $binary -PathType Leaf)) { throw 'Missing executable.' }
Assert-CleanPublicOutput
New-Item -ItemType Directory -Force -Path $releaseDir | Out-Null
if ($HistoryRoot) {
    $seed = Join-Path $PSScriptRoot 'seed_portable.py'
    & $Python $seed $HistoryRoot $dataDir $LegacyDatabase
    if ($LASTEXITCODE -ne 0) { throw 'History import failed.' }
} else {
    New-Item -ItemType Directory -Force -Path $dataDir | Out-Null
}
$targetExe = Join-Path $releaseDir "$exeName.exe"
Copy-Item -LiteralPath $binary -Destination $targetExe -Force
New-Item -ItemType File -Force -Path (Join-Path $releaseDir 'portable_mode.flag') | Out-Null
Get-Item -LiteralPath $targetExe | Select-Object FullName, Length
