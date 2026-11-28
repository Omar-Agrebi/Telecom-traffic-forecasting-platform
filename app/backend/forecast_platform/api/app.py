"""FastAPI application: `uvicorn forecast_platform.api.app:app --port 8000` (docs at /docs)."""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from ..core.config import settings
from ..data import loaders
from ..db.session import init_db, session_scope
from . import anomalies, datasets, experiments, forecasts, kpis, system

NO_DATASET_MSG = "run the dataset generator first: python generate.py --preset full"


def startup() -> None:
    settings.ensure_dirs()
    init_db()
    system.STATE["builtin_error"] = None
    try:
        loaders.register_builtin()
    except loaders.DatasetMissing as e:
        system.STATE["builtin_error"] = f"{NO_DATASET_MSG} ({e})"
    except Exception as e:  # noqa: BLE001
        system.STATE["builtin_error"] = f"built-in dataset could not be registered: {type(e).__name__}: {e}"
    with session_scope() as s:
        datasets.sync_datasets(s)


@asynccontextmanager
async def lifespan(app: FastAPI):
    startup()
    if not system.STATE.get("builtin_error"):
        anomalies.warm("builtin")  # background: first visit to the anomaly lab then hits a warm cache
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="Telecom Forecasting Platform API", version="0.6.0", lifespan=lifespan,
                  docs_url="/docs", openapi_url="/openapi.json")
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                       allow_methods=["*"], allow_headers=["*"], allow_credentials=False)
    for r in (system.router, datasets.router, experiments.router, forecasts.router, kpis.router, anomalies.router):
        app.include_router(r, prefix="/api")
    from . import capacity
    app.include_router(capacity.router, prefix="/api")

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        msgs = [f"{'.'.join(str(x) for x in e['loc'] if x != 'body')}: {e['msg']}" for e in exc.errors()]
        return JSONResponse({"detail": "; ".join(msgs), "errors": [{"loc": list(map(str, e["loc"])), "msg": e["msg"]}
                                                                    for e in exc.errors()]}, status_code=422)

    @app.exception_handler(KeyError)
    async def _keyerror(_: Request, exc: KeyError):
        return JSONResponse({"detail": f"not found: {exc}"}, status_code=404)

    @app.exception_handler(ValueError)
    async def _valueerror(_: Request, exc: ValueError):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    return app


app = create_app()
