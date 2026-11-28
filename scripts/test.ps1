# Windows equivalent of `make test`.
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root "app\.venv\Scripts\python.exe"
Set-Location (Join-Path $root "app\backend"); & $py -m pytest -q tests
Set-Location (Join-Path $root "app\frontend"); npm run build
