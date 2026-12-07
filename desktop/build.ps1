# Build dist\AI Ticker.exe (single file, no console window).
# Run from anywhere:  powershell -ExecutionPolicy Bypass -File desktop\build.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root ".venv\Scripts\python.exe"

& $py (Join-Path $root "desktop\make_icon.py")
& $py -m PyInstaller --noconfirm --clean --onefile --windowed `
    --name "AI Ticker" `
    --icon (Join-Path $root "desktop\assets\icon.ico") `
    --add-data "$(Join-Path $root 'feeds.json');." `
    --add-data "$(Join-Path $root 'desktop\assets');desktop\assets" `
    --paths $root `
    --distpath (Join-Path $root "dist") `
    --workpath (Join-Path $root "build\pyinstaller") `
    --specpath (Join-Path $root "build") `
    (Join-Path $root "desktop\run.py")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
Get-Item (Join-Path $root "dist\AI Ticker.exe") | Select-Object FullName, Length, LastWriteTime
