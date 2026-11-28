# Windows equivalent of `make demo`: quick-demo benchmark through the CLI plus the HTML report.
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root "app\.venv\Scripts\python.exe"
Set-Location (Join-Path $root "app\backend")
& $py -m forecast_platform.cli benchmark --config configs/quick_demo.yaml --out ../../storage/cli_runs/quick_demo --report
