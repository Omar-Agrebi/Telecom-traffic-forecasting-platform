"""Forecast-mode endpoints. Jobs are queued here; results (forecast.parquet, alerts.csv) are written by the
forecasting module (a later milestone), so reading them returns 404 until they exist."""
from __future__ import annotations

import io
import shutil
import uuid
import zipfile
from pathlib import Path

import pandas as pd
from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict
from sqlmodel import Session, select

from ..core.config import FREQS, settings
from ..db.models import Experiment, Forecast, jdumps, jloads, now
from ..db.session import get_session
from ..models import registry
from .util import bad, ready_meta, records, split_csv

router = APIRouter(tags=["forecasts"])
TERMINAL = ("done", "failed", "cancelled")


class ForecastIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_id: str = "builtin"
    model: str | None = None            # default: best model of the latest finished experiment on the dataset
    experiment_id: str | None = None    # take the model (and its settings) from this experiment
    target: str = "traffic_mb"
    freq: str = "h"
    horizon: int = 24
    cutoff: str | None = None           # forecast origin; default = end of the data
    cells: list[str] | None = None
    area_types: list[str] | None = None
    n_cells: int | None = None
    use_covariates: bool = True
    preset: str = "standard"
    threshold_pct: float = 0.8          # alert when P90 load exceeds this fraction of capacity
    weather: str = "auto"               # auto | forecast_api | simulated


class ForecastOut(BaseModel):
    id: str
    model: str
    dataset_id: str
    status: str
    created: str
    started: str | None = None
    finished: str | None = None
    error: str | None = None
    cancel_requested: bool = False
    config: dict = {}
    summary: dict | None = None
    log: str | None = None
    has_results: bool = False


def fc_dir(fc_id: str) -> Path:
    return settings.forecasts_dir / fc_id


def fc_out(row: Forecast, detail: bool = False) -> ForecastOut:
    return ForecastOut(id=row.id, model=row.model, dataset_id=row.dataset_id, status=row.status, created=row.created,
                       started=row.started, finished=row.finished, error=row.error,
                       cancel_requested=row.cancel_requested, config=jloads(row.config),
                       summary=jloads(row.summary, None) if row.summary else None,
                       log=row.log if detail else None, has_results=(fc_dir(row.id) / "forecast.parquet").exists())


def get_fc(session: Session, fc_id: str) -> Forecast:
    row = session.get(Forecast, fc_id)
    if row is None:
        bad(f"forecast not found: {fc_id}", 404)
    return row


@router.post("/forecasts", response_model=ForecastOut, status_code=201)
def create_forecast(body: ForecastIn, session: Session = Depends(get_session)):
    meta = ready_meta(body.dataset_id)
    cfg = body.model_dump()
    if body.freq not in FREQS:
        bad(f"freq must be one of {list(FREQS)}")
    if body.horizon < 1 or not (0 < body.threshold_pct <= 2):
        bad("horizon must be >= 1 and threshold_pct a fraction such as 0.8")
    if body.target not in meta.get("numeric_columns", []):
        bad(f"unknown target {body.target!r}")
    if body.cutoff:
        try:
            pd.Timestamp(body.cutoff)
        except Exception:  # noqa: BLE001
            bad("cutoff must be an ISO timestamp")
    model = body.model
    cfg["model_chosen_automatically"] = not body.model
    if body.experiment_id:
        e = session.get(Experiment, body.experiment_id)
        if e is None:
            bad(f"experiment not found: {body.experiment_id}", 404)
        model = model or e.best_model
    if not model:
        e = session.exec(select(Experiment).where(Experiment.dataset_id == body.dataset_id,
                                                  Experiment.status == "done")
                         .order_by(Experiment.created.desc())).first()
        model = e.best_model if e else None
        if not model:
            bad("no model given and no finished experiment on this dataset to take the best model from")
    base = model.removesuffix("+cov")
    if base not in registry.REGISTRY:
        bad(f"unknown model {model!r}; available: {sorted(registry.REGISTRY)}")
    info = registry.get_info(base)
    if info.supports_exog:   # use_covariates decides the variant of a covariate-capable model
        model = f"{base}+cov" if body.use_covariates else base
    cfg["model"] = model
    cfg["threshold"] = body.threshold_pct
    row = Forecast(id="f_" + uuid.uuid4().hex[:8], model=model, dataset_id=body.dataset_id, status="queued",
                   config=jdumps(cfg), created=now())
    session.add(row)
    session.commit()
    return fc_out(row, detail=True)


@router.get("/forecasts", response_model=list[ForecastOut])
def list_forecasts(dataset_id: str | None = None, limit: int = Query(100, ge=1, le=1000),
                   session: Session = Depends(get_session)):
    q = select(Forecast).order_by(Forecast.created.desc())
    if dataset_id:
        q = q.where(Forecast.dataset_id == dataset_id)
    return [fc_out(r) for r in session.exec(q.limit(limit)).all()]


@router.get("/forecasts/{fc_id}", response_model=ForecastOut)
def get_forecast(fc_id: str, session: Session = Depends(get_session)):
    return fc_out(get_fc(session, fc_id), detail=True)


@router.post("/forecasts/{fc_id}/cancel", response_model=ForecastOut)
def cancel_forecast(fc_id: str, session: Session = Depends(get_session)):
    row = get_fc(session, fc_id)
    if row.status in TERMINAL:
        bad(f"forecast already {row.status}", 409)
    row.cancel_requested = True
    if row.status == "queued":
        row.status, row.finished = "cancelled", now()
    session.add(row)
    session.commit()
    return fc_out(row, detail=True)


@router.delete("/forecasts/{fc_id}")
def delete_forecast(fc_id: str, session: Session = Depends(get_session)):
    row = get_fc(session, fc_id)
    if row.status in ("queued", "running"):
        bad(f"forecast is {row.status}; cancel it first", 409)
    session.delete(row)
    session.commit()
    shutil.rmtree(fc_dir(fc_id), ignore_errors=True)
    return {"deleted": fc_id}


def _need(fc_id: str, name: str, row: Forecast) -> Path:
    p = fc_dir(fc_id) / name
    if not p.exists():
        bad(f"{name} is not available for forecast {fc_id} (status: {row.status}"
            + (f", error: {row.error}" if row.error else "") + "). Forecast results are produced by the "
            "forecast mode module (a later milestone).", 404)
    return p


@router.get("/forecasts/{fc_id}/forecast")
def forecast_points(fc_id: str, cell_id: str | None = None, session: Session = Depends(get_session)):
    row = get_fc(session, fc_id)
    df = pd.read_parquet(_need(fc_id, "forecast.parquet", row))
    cl = split_csv(cell_id)
    if cl:
        col = "unique_id" if "unique_id" in df else "cell_id"
        df = df[df[col].astype(str).isin(cl)]
    return {"forecast_id": fc_id, "rows": records(df)}


@router.get("/forecasts/{fc_id}/alerts")
def alerts(fc_id: str, session: Session = Depends(get_session)):
    row = get_fc(session, fc_id)
    df = pd.read_csv(_need(fc_id, "alerts.csv", row))
    return {"forecast_id": fc_id, "threshold_pct": jloads(row.config).get("threshold_pct"), "n_alerts": int(df["alert"].astype(bool).sum()) if "alert" in df else 0,
            "rows": records(df)}


@router.get("/forecasts/{fc_id}/export", response_model=None)
def export_forecast(fc_id: str, format: str = Query("csv", pattern="^(csv|html)$"),
                    session: Session = Depends(get_session)):
    row = get_fc(session, fc_id)
    if format == "html":
        _need(fc_id, "forecast.parquet", row)
        from ..reports.html_report import build_forecast_report
        html = build_forecast_report(fc_dir(fc_id), fc_id, jloads(row.config), row.dataset_id, row.created)
        return Response(html, media_type="text/html; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{fc_id}.html"'})
    pq = _need(fc_id, "forecast.parquet", row)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("forecast.csv", pd.read_parquet(pq).to_csv(index=False))
        a = fc_dir(fc_id) / "alerts.csv"
        if a.exists():
            z.write(a, "alerts.csv")
        z.writestr("config.json", row.config)
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{fc_id}.zip"'})
