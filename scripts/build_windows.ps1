# Build Utter.exe (+ optional installer) on Windows.
#   .\scripts\build_windows.ps1            -> dist\Utter\Utter.exe
#   .\scripts\build_windows.ps1 -Installer -> also dist\Utter-<ver>-Setup.exe (needs Inno Setup 6, `iscc` on PATH)
#   .\scripts\build_windows.ps1 -SkipTests -> don't run pytest first
param(
    [switch]$Installer,
    [switch]$SkipTests
)
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

# PowerShell carries on after a failing program, so every call needs this check.
function Assert-Ok([string]$Step) {
    if ($LASTEXITCODE -ne 0) { throw "$Step failed (exit code $LASTEXITCODE)" }
}

if (-not (Test-Path ".venv")) {
    py -3.12 -m venv .venv
    Assert-Ok "Creating .venv"
}
. .\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
Assert-Ok "Upgrading pip"
pip install -r requirements-dev.txt
Assert-Ok "Installing the requirements"

if (-not $SkipTests) {
    python -m pytest -q tests
    Assert-Ok "The test run"
}

if (Test-Path dist\Utter) { Remove-Item -Recurse -Force dist\Utter }
pyinstaller --noconfirm --clean packaging\utter.spec
Assert-Ok "PyInstaller"
python scripts\check_package.py --bundle dist\Utter\Utter.exe
Assert-Ok "The package check"

$version = (python -c "import sys; sys.path.insert(0,'src'); import utter; print(utter.__version__)").Trim()
Assert-Ok "Reading the version"
Write-Host "Built dist\Utter\Utter.exe (v$version)"

$zip = "dist\Utter-$version-portable.zip"
if (Test-Path $zip) { Remove-Item -Force $zip }
Compress-Archive -Path dist\Utter\* -DestinationPath $zip
Write-Host "Portable zip: $zip"

if ($Installer) {
    iscc /DMyAppVersion=$version packaging\installer.iss
    Assert-Ok "Inno Setup"
    Write-Host "Installer: dist\Utter-$version-Setup.exe"
}
