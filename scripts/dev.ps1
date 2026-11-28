# Windows equivalent of `make dev`: starts the API, the worker and the frontend in three windows.
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root "app\.venv\Scripts\python.exe"
$backend = Join-Path $root "app\backend"
$frontend = Join-Path $root "app\frontend"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$backend'; & '$py' -m uvicorn forecast_platform.api.app:app --port 8000"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$backend'; & '$py' -m forecast_platform.worker"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$frontend'; npm run dev"
Write-Host "API http://127.0.0.1:8000/docs  |  UI http://localhost:5173"
