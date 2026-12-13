# Build dist\ROMarketTracker-<version>.zip. Run on Windows. Normally run by GitHub Actions
# (.github/workflows/build-windows.yml); locally it needs Python 3.12 as `py -3.12`.
#   WSL:  powershell.exe -ExecutionPolicy Bypass -File scripts/build-windows.ps1
# Save this file as UTF-8 with BOM (Windows PowerShell 5.1 reads BOM-less files as cp932).
param(
    # Python 3.12 used to create the build venv. CI passes setup-python's python.exe.
    [string]$PythonExe = ''
)
$ErrorActionPreference = 'Stop'

function Check-Exit([string]$what) {
    if ($LASTEXITCODE -ne 0) { throw "$what failed (exit code $LASTEXITCODE)" }
}

# $PSScriptRoot, not the working directory: from WSL the working directory is \\wsl.localhost\...
$Repo = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$Work = Join-Path $env:TEMP 'rotracker-build'

# 1. Copy the repository to a local folder (building from the WSL path is slow and can break).
robocopy $Repo $Work /MIR /XD .git .venv data logs dist node_modules .superpowers /NFL /NDL /NJH /NJS /NP
if ($LASTEXITCODE -ge 8) { throw "robocopy failed (exit code $LASTEXITCODE)" }   # 1-7 are success
$global:LASTEXITCODE = 0

Set-Location $Work

# 2. venv and pinned dependencies
if ($PythonExe) { & $PythonExe -m venv --clear .venv } else { py -3.12 -m venv --clear .venv }
Check-Exit 'create venv'
$Py = Join-Path $Work '.venv\Scripts\python.exe'
& $Py -m pip install -r requirements-windows.txt; Check-Exit 'pip install'

# 3. icon and version resource
& $Py packaging\make_icon.py; Check-Exit 'make_icon.py'
& $Py packaging\version_info.py; Check-Exit 'version_info.py'

# 4. PyInstaller
& $Py -m PyInstaller packaging\rotracker.spec --noconfirm; Check-Exit 'PyInstaller'

# 5. Readme (copied by wildcard so this script has no Japanese file name) and licence texts
$App = Join-Path $Work 'dist\ROMarketTracker'
Copy-Item (Join-Path $Work 'packaging\*.txt') $App -Include '*.txt' -Exclude 'chartjs-LICENSE.txt', 'version_info.txt'
& $Py packaging\collect_licenses.py (Join-Path $App 'LICENSES'); Check-Exit 'collect_licenses.py'
foreach ($p in 'ROMarketTracker.exe', 'LICENSES') {
    if (-not (Test-Path (Join-Path $App $p))) { throw "missing in build output: $p" }
}

# 6. zip
$Version = (& $Py -c "import rotracker; print(rotracker.__version__)").Trim(); Check-Exit 'read version'
$Zip = Join-Path $Work "dist\ROMarketTracker-$Version.zip"
# zipfile writes UTF-8 entry names; Compress-Archive (PS 5.1) would use the system code page.
& $Py packaging\make_zip.py $App $Zip; Check-Exit 'make_zip.py'

# 7. Copy the zip back into the repository's dist\
$Out = Join-Path $Repo 'dist'
New-Item -ItemType Directory -Force $Out | Out-Null
Copy-Item $Zip $Out -Force
Write-Host ("Built: " + (Join-Path $Out (Split-Path $Zip -Leaf)) + "  (" + [math]::Round((Get-Item $Zip).Length / 1MB, 1) + " MB)")
