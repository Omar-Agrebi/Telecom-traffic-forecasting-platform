# Telecom forecasting platform. Works with GNU make from Git Bash on Windows, or on Linux/macOS.
ifeq ($(OS),Windows_NT)
PY := app/.venv/Scripts/python.exe
else
PY := app/.venv/bin/python
endif
BACKEND := app/backend
FRONTEND := app/frontend

.PHONY: setup dev api worker web test lint demo standard build

setup:            ## create the app venv, install Python and Node dependencies
	uv venv app/.venv --python 3.11
	uv pip install --python $(PY) torch==2.14.1 --index-url https://download.pytorch.org/whl/cu126
	uv pip install --python $(PY) -r $(BACKEND)/requirements-app.txt
	cd $(FRONTEND) && npm install

api:              ## FastAPI on http://127.0.0.1:8000 (docs at /docs)
	cd $(BACKEND) && ../../$(PY) -m uvicorn forecast_platform.api.app:app --port 8000

worker:           ## job worker (runs experiments and forecasts one at a time)
	cd $(BACKEND) && ../../$(PY) -m forecast_platform.worker

web:              ## Vite dev server on http://localhost:5173 (proxies /api to :8000)
	cd $(FRONTEND) && npm run dev

dev:              ## backend + worker + frontend together (Ctrl+C stops all)
	$(MAKE) -j3 api worker web

test:             ## backend tests + frontend type-check/build
	cd $(BACKEND) && ../../$(PY) -m pytest -q tests
	cd $(FRONTEND) && npm run build

lint:
	cd $(BACKEND) && ../../$(PY) -m ruff check forecast_platform tests
	cd $(FRONTEND) && npm run lint

demo:             ## quick demo benchmark through the CLI (< 10 min), then the HTML report
	cd $(BACKEND) && ../../$(PY) -m forecast_platform.cli benchmark --config configs/quick_demo.yaml --out ../../storage/cli_runs/quick_demo --report

standard:         ## standard benchmark (all cells, 28 origins; about 1-2 h)
	cd $(BACKEND) && ../../$(PY) -m forecast_platform.cli benchmark --config configs/standard.yaml --out ../../storage/cli_runs/standard --report

build:
	cd $(FRONTEND) && npm run build
