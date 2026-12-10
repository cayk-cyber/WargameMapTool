# build.ps1 — one-shot build wrapper for WargameMapTool.
#
# Workflow:
#   1. Bumps the patch (third) digit in app/version.py via bump_version.py.
#   2. Runs PyInstaller with the project's standard CLI args.
#
# Usage:
#   .\build.ps1          # bump + build
#   .\build.ps1 -NoBump  # skip the version bump (e.g. hotfix rebuild)
#
# The script aborts if any step fails (bump error, PyInstaller error).

param(
    [switch] $NoBump
)

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Definition
Set-Location $ScriptDir

if (-not $NoBump) {
    Write-Host "[build.ps1] Bumping patch version..." -ForegroundColor Cyan
    python "bump_version.py"
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[build.ps1] Version bump failed - aborting." -ForegroundColor Red
        exit $LASTEXITCODE
    }
} else {
    Write-Host "[build.ps1] -NoBump given, skipping version bump." -ForegroundColor Yellow
}

Write-Host "[build.ps1] Running PyInstaller..." -ForegroundColor Cyan
pyinstaller `
    --onedir `
    --windowed `
    --noconfirm `
    --icon=assets/icon.ico `
    --add-data "assets;assets" `
    --hidden-import PySide6.QtPrintSupport `
    --name WargameMapTool `
    main.py

if ($LASTEXITCODE -ne 0) {
    Write-Host "[build.ps1] PyInstaller failed." -ForegroundColor Red
    exit $LASTEXITCODE
}

Write-Host "[build.ps1] Build finished successfully." -ForegroundColor Green
