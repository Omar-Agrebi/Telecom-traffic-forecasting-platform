"""Experiment endpoints: create/list/cancel/delete, progress, results, estimate, export."""
from __future__ import annotations

import asyncio
import io
import json
import shutil
import uuid
import zipfile
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict
from sqlmodel import Session, select
from sse_starlette.sse import EventSourceResponse

from ..core.config import FREQS, settings
from ..data import loaders
from ..data.features import CovariateSpec
from ..db.models import Experiment, jdumps, jloads, now
from ..db.session import get_session, session_scope
from ..evaluation import explain as X
from ..evaluation import metrics as M
from ..evaluation.diagnostics import diagnostics as compute_diagnostics
from ..evaluation.ensemble import with_ensembles
from ..evaluation.backtest import (ExperimentConfig, build_variants, covariate_gain, leaderboard, select_cells,
                                   validate_window)
from ..evaluation.segments import SEGMENTS, filter_segment, parse_segment
from ..evaluation.splits import make_folds, normalise_window_end
from ..models import registry
from ..worker import read_timings
from .util import bad, clean, points_cache, read_points, ready_meta, records, result_cache, split_csv

router = APIRouter(tags=["experiments"])
TERMINAL = ("done", "failed", "cancelled")


# --------------------------------------------------------------------------- schemas

class ExperimentIn(BaseModel):
    """Fields of ExperimentConfig; anything omitted takes the engine default."""
    model_config = ConfigDict(extra="forbid")
    name: str | None = None
    dataset_id: str | None = None
    target: str | None = None
    cells: list[str] | None = None
    area_types: list[str] | None = None
    n_cells: int | None = None
    freq: str | None = None
    horizon: int | None = None
    train_start: str | None = None
    eval_start: str | None = None
    eval_end: str | None = None
    validation_start: str | None = None
    validation_end: str | None = None
    step: int | None = None
    refit_every: int | None = None
    models: list[str] | None = None
    preset: str | None = None
    model_params: dict[str, Any] | None = None
    covariates: dict[str, Any] | None = None
    missing: str | None = None
    train_windows_weeks: dict[str, Any] | None = None
    foundation_context: int | None = None
    final_evaluation: bool | None = None
    baseline: str | None = None
    seed: int | None = None
    n_jobs: int | None = None


class ExperimentOut(BaseModel):
    id: str
    name: str
    dataset_id: str
    status: str
    created: str
    started: str | None = None
    finished: str | None = None
    runtime_sec: float | None = None
    best_model: str | None = None
    error: str | None = None
    cancel_requested: bool = False
    percent: float = 0.0
    config: dict = {}
    summary: dict | None = None
    log: str | None = None


def exp_out(row: Experiment, detail: bool = False) -> ExperimentOut:
    prog = jloads(row.progress)
    summary = jloads(row.summary, None) if row.summary else None
    if summary and not detail:
        summary = {k: summary.get(k) for k in ("n_cells", "n_origins", "n_refits", "beats_baseline", "best_model")}
    return ExperimentOut(
        id=row.id, name=row.name, dataset_id=row.dataset_id, status=row.status, created=row.created,
        started=row.started, finished=row.finished, runtime_sec=row.runtime_sec, best_model=row.best_model,
        error=row.error, cancel_requested=row.cancel_requested, percent=100.0 if row.status == "done" else
        float(prog.get("percent", 0.0)), config=jloads(row.config), summary=summary,
        log=row.log if detail else None)


def get_row(session: Session, exp_id: str) -> Experiment:
    row = session.get(Experiment, exp_id)
    if row is None:
        bad(f"experiment not found: {exp_id}", 404)
    return row


def exp_dir(exp_id: str) -> Path:
    return settings.experiments_dir / exp_id


# --------------------------------------------------------------------------- validation / estimate

def validate_config(body: ExperimentIn) -> tuple[ExperimentConfig, dict]:
    d = body.model_dump(exclude_unset=True)
    cfg = ExperimentConfig.from_dict(d)
    meta = ready_meta(cfg.dataset_id)
    errors = []
    if cfg.freq not in FREQS:
        bad(f"freq must be one of {list(FREQS)}")
    if FREQS[cfg.freq][1] < meta.get("base_freq_seconds", 0):
        bad(f"freq {cfg.freq} is finer than the dataset's base frequency {meta.get('base_freq')}")
    if not cfg.models:
        bad("select at least one model")
    unknown = [m for m in cfg.models if m not in registry.REGISTRY]
    if unknown:
        bad(f"unknown model(s) {unknown}; available: {sorted(registry.REGISTRY)}")
    if cfg.baseline not in registry.REGISTRY:
        bad(f"unknown baseline {cfg.baseline!r}")
    if cfg.preset not in ("fast", "standard"):
        errors.append("preset must be fast or standard")
    if cfg.missing not in ("none", "linear", "seasonal"):
        errors.append("missing must be none, linear or seasonal")
    for k in ("horizon", "step", "refit_every"):
        if int(getattr(cfg, k)) < 1:
            errors.append(f"{k} must be >= 1")
    if cfg.n_cells is not None and cfg.n_cells < 1:
        errors.append("n_cells must be >= 1")
    if cfg.target not in meta.get("numeric_columns", []):
        errors.append(f"target {cfg.target!r} is not a numeric column of the dataset "
                      f"({meta.get('numeric_columns', [])})")
    if errors:
        bad("; ".join(errors))
    try:
        validate_window(cfg, meta)
        spec = CovariateSpec.from_dict((cfg.covariates or {}).get("spec")) if (cfg.covariates or {}).get("use") \
            else CovariateSpec.none()
        spec.lags(cfg.horizon)
        static = loaders.load_cells(cfg.dataset_id)
        cells = static["cell_id"].tolist() if static is not None else []
        if not cells:
            bad("the dataset has no cells table; add a cells file to the upload")
        select_cells(cfg, static, cells)
        folds = make_folds(cfg.eval_start, normalise_window_end(cfg.eval_end, cfg.freq), cfg.freq, cfg.horizon,
                           cfg.step, cfg.refit_every, data_end=meta.get("end"))
        if not folds:
            bad("the evaluation window is too short for one forecast origin with this horizon")
    except ValueError as e:
        bad(str(e))
    return cfg, meta


# default seconds per series (per fit, per fold prediction) before any calibration; measured on a laptop CPU,
# hourly data (storage/cli_runs/m3_quick). Others are rough guesses and flagged as such.
DEFAULT_TIMING = {
    "seasonal_naive": (0.001, 0.001), "auto_ets": (0.25, 0.02), "auto_arima": (11.5, 0.2),
    "prophet": (0.5, 0.35), "lightgbm": (0.5, 0.02), "xgboost": (0.7, 0.03),
    "lstm": (3.0, 0.05), "gru": (3.0, 0.05), "nbeats": (4.0, 0.05), "patchtst": (4.0, 0.05),
    "chronos": (0.0, 0.4),
}
FAMILY_DEFAULT = {"baseline": (0.001, 0.001), "statistical": (2.0, 0.2), "machine_learning": (0.6, 0.03),
                  "deep_learning": (3.0, 0.05), "foundation": (0.0, 0.4)}


def fmt_seconds(s: float) -> str:
    if s < 90:
        return f"{s:.0f} s"
    if s < 5400:
        return f"{s / 60:.0f} min"
    return f"{s / 3600:.1f} h"


def estimate(cfg: ExperimentConfig, meta: dict) -> dict:
    static = loaders.load_cells(cfg.dataset_id)
    cells = select_cells(cfg, static, static["cell_id"].tolist())
    folds = make_folds(cfg.eval_start, normalise_window_end(cfg.eval_end, cfg.freq), cfg.freq, cfg.horizon,
                       cfg.step, cfg.refit_every, data_end=meta.get("end"))
    n_refits = sum(f.refit for f in folds)
    timings = read_timings()
    variants = build_variants(cfg)
    if cfg.baseline not in [v.model for v in variants]:
        variants.insert(0, type(variants[0])(cfg.baseline, cfg.baseline, False, "baseline"))
    rows, total = [], 0.0
    for v in variants:
        t = timings.get(f"{v.name}|{cfg.freq}")
        if t:
            fit, pred, calibrated = t["fit_per_series_per_fit"], t["predict_per_series_per_fold"], True
        else:
            fit, pred = DEFAULT_TIMING.get(v.model) or FAMILY_DEFAULT.get(v.family, (1.0, 0.1))
            if v.use_exog:
                fit *= 1.5
            if cfg.preset == "fast" and v.family in ("deep_learning", "statistical"):
                fit *= 0.6
            calibrated = False
        sec = len(cells) * (n_refits * fit + len(folds) * pred)
        total += sec
        rows.append({"variant": v.name, "model": v.model, "family": v.family, "seconds": round(sec, 1),
                     "human": fmt_seconds(sec), "calibrated": calibrated})
    return {"total_sec": round(total, 1), "total_human": fmt_seconds(total), "n_cells": len(cells),
            "n_origins": len(folds), "n_refits": n_refits, "per_model": rows,
            "calibrated": all(r["calibrated"] for r in rows),
            "note": "estimate from stored per-model timings (updated after every finished run); "
                    "uncalibrated rows use default guesses and may be off by a factor of 2-3"}


@router.post("/estimate")
def estimate_run_time(body: ExperimentIn):
    cfg, meta = validate_config(body)
    return estimate(cfg, meta)


# --------------------------------------------------------------------------- CRUD

@router.post("/experiments", response_model=ExperimentOut, status_code=201)
def create_experiment(body: ExperimentIn, session: Session = Depends(get_session)):
    cfg, meta = validate_config(body)
    if not body.name:
        cfg.name = f"{meta.get('name', cfg.dataset_id)}: {', '.join(cfg.models[:3])}" + ("..." if len(cfg.models) > 3 else "")
    row = Experiment(id="e_" + uuid.uuid4().hex[:8], name=cfg.name, dataset_id=cfg.dataset_id, status="queued",
                     config=jdumps(cfg.to_dict()), created=now())
    session.add(row)
    session.commit()
    return exp_out(row, detail=True)


@router.get("/experiments", response_model=list[ExperimentOut])
def list_experiments(dataset_id: str | None = None, status: str | None = None, limit: int = Query(100, ge=1, le=1000),
                     session: Session = Depends(get_session)):
    q = select(Experiment).order_by(Experiment.created.desc())
    if dataset_id:
        q = q.where(Experiment.dataset_id == dataset_id)
    if status:
        q = q.where(Experiment.status == status)
    return [exp_out(r) for r in session.exec(q.limit(limit)).all()]


@router.get("/experiments/{exp_id}", response_model=ExperimentOut)
def get_experiment(exp_id: str, session: Session = Depends(get_session)):
    return exp_out(get_row(session, exp_id), detail=True)


@router.delete("/experiments/{exp_id}")
def delete_experiment(exp_id: str, session: Session = Depends(get_session)):
    row = get_row(session, exp_id)
    if row.status in ("queued", "running"):
        bad(f"experiment is {row.status}; cancel it first", 409)
    session.delete(row)
    session.commit()
    shutil.rmtree(exp_dir(exp_id), ignore_errors=True)
    result_cache.drop_prefix(str(exp_dir(exp_id)))
    points_cache.drop_prefix(str(exp_dir(exp_id)))
    return {"deleted": exp_id}


@router.post("/experiments/{exp_id}/cancel", response_model=ExperimentOut)
def cancel_experiment(exp_id: str, session: Session = Depends(get_session)):
    row = get_row(session, exp_id)
    if row.status in TERMINAL:
        bad(f"experiment already {row.status}", 409)
    row.cancel_requested = True
    if row.status == "queued":
        row.status, row.finished = "cancelled", now()
    session.add(row)
    session.commit()
    return exp_out(row, detail=True)


# --------------------------------------------------------------------------- progress

def progress_payload(row: Experiment, log_lines: int = 20) -> dict:
    prog = jloads(row.progress)
    elapsed = None
    if row.started:
        end = pd.Timestamp(row.finished) if row.finished else pd.Timestamp.now()
        elapsed = round((end - pd.Timestamp(row.started)).total_seconds(), 1)
    return {"id": row.id, "status": row.status, "cancel_requested": row.cancel_requested, "error": row.error,
            "percent": 100.0 if row.status == "done" else prog.get("percent", 0.0), "elapsed_sec": elapsed,
            "n_folds": prog.get("n_folds", 0), "order": prog.get("order", []), "variants": prog.get("variants", {}),
            "log_tail": (row.log or "").splitlines()[-log_lines:]}


@router.get("/experiments/{exp_id}/progress", response_model=None)
async def progress(exp_id: str, stream: bool = False, log_lines: int = Query(20, ge=0, le=500)):
    with session_scope() as s:
        row = get_row(s, exp_id)
        first = progress_payload(row, log_lines)
    if not stream:
        return first

    async def gen():
        payload, last = first, None
        while True:
            dump = json.dumps(clean(payload))
            if dump != last:
                yield {"event": "progress", "data": dump}
                last = dump
            if payload["status"] in TERMINAL:
                yield {"event": "end", "data": json.dumps({"status": payload["status"]})}
                return
            await asyncio.sleep(1.0)
            with session_scope() as s:
                r = s.get(Experiment, exp_id)
                if r is None:
                    yield {"event": "end", "data": json.dumps({"status": "deleted"})}
                    return
                payload = progress_payload(r, log_lines)

    return EventSourceResponse(gen())


# --------------------------------------------------------------------------- results

def _results(session: Session, exp_id: str) -> tuple[Experiment, Path, pd.DataFrame, dict]:
    row = get_row(session, exp_id)
    p = exp_dir(exp_id) / "forecasts.parquet"
    if not p.exists():
        bad(f"no results yet for experiment {exp_id} (status: {row.status})", 404)
    pts = read_points(p)
    summary = jloads(row.summary, None) if row.summary else None
    status = (summary or {}).get("models") or {
        m: {"model": m.removesuffix("+cov"), "family": "?", "use_exog": m.endswith("+cov"), "status": "done",
            "fit_time": 0.0, "predict_time": 0.0, "n_fits": 0} for m in pts["model"].astype(str).unique()}
    return row, p, pts, status


def _stamp(p: Path) -> int:
    return p.stat().st_mtime_ns


def _maybe_ensembles(p: Path, pts: pd.DataFrame, status: dict, baseline: str,
                     on: bool) -> tuple[pd.DataFrame, dict, dict | None]:
    """Points / status extended with the post-hoc ensembles (cached on the parquet mtime) when `on`."""
    if not on:
        return pts, status, None
    return result_cache.get((f"{p}|ens|{baseline}", _stamp(p)), lambda: with_ensembles(pts, status, baseline))


def _sort_leaderboard(lb: pd.DataFrame, metric: str) -> pd.DataFrame:
    if metric not in lb.columns:
        bad(f"unknown metric {metric!r}; one of {[c for c in M.METRIC_NAMES + ['mase_median', 'mean_rank'] if c in lb.columns]}")
    key = (lb[metric] - 0.8).abs() if metric == "coverage" else lb[metric]
    asc = not (M.LOWER_IS_BETTER.get(metric) is False)
    out = lb.assign(_k=key).sort_values("_k", ascending=asc, na_position="last").drop(columns="_k")
    out.insert(0, "rank", range(1, len(out) + 1))
    return out.reset_index(drop=True)


@router.get("/experiments/{exp_id}/leaderboard")
def get_leaderboard(exp_id: str, metric: str = "mase", segment: str | None = None, ensembles: bool = False,
                    session: Session = Depends(get_session)):
    """Leaderboard; `ensembles=1` adds the post-hoc ensemble rows (family `ensemble`, see evaluation/ensemble.py)."""
    row, p, pts, status = _results(session, exp_id)
    try:
        parse_segment(segment)
    except ValueError as e:
        bad(str(e))
    cfg = jloads(row.config)
    pts, status, ens_info = _maybe_ensembles(p, pts, status, cfg.get("baseline", "seasonal_naive"), ensembles)

    def build():
        sub = filter_segment(pts, segment)
        if len(sub) == 0:
            bad(f"no forecast points in segment {segment!r}", 404)
        lb = leaderboard(pts, status, cfg.get("baseline", "seasonal_naive"), cfg.get("horizon", 24),
                         segment_filter=lambda d: filter_segment(d, segment))
        return lb, covariate_gain(lb)

    lb, gain = result_cache.get((f"{p}|lb|{segment}|ens={int(ensembles)}", _stamp(p)), build)
    lb = _sort_leaderboard(lb, metric)
    return {"experiment_id": exp_id, "metric": metric, "segment": segment or "all",
            "baseline": cfg.get("baseline", "seasonal_naive"), "horizon": cfg.get("horizon"),
            "segments_available": {d: sorted(map(str, pts[d].dropna().unique())) for d in SEGMENTS if d in pts},
            "rows": records(lb), "covariate_gain": records(gain), "ensembles": clean(ens_info)}


def _metrics_by(pts: pd.DataFrame, by: str, baseline: str) -> pd.DataFrame:
    if by == "model":
        return M.evaluate(pts, baseline)
    if by == "cell":
        pc = M.per_cell_metrics(pts).rename(columns={"unique_id": "cell_id"})
        if "area_type" in pts:
            at = pts.drop_duplicates("unique_id").set_index("unique_id")["area_type"].astype(str)
            pc.insert(2, "area_type", pc["cell_id"].map(at))
        return pc
    if by == "horizon":
        rows = []
        ok = pts[np.isfinite(pts["y"].to_numpy(float))]
        for (model, step), g in ok.groupby(["model", "step"], observed=True):
            rows.append({"model": model, "step": int(step), **M.point_metrics(g)})
        return pd.DataFrame(rows).sort_values(["model", "step"]).reset_index(drop=True)
    rows = []  # segment
    for dim in SEGMENTS:
        if dim not in pts:
            continue
        for val in sorted(map(str, pts[dim].dropna().unique())):
            e = M.evaluate(pts[pts[dim].astype(str) == val], baseline)
            if len(e):
                rows.append(e.assign(dimension=dim, value=val))
    out = pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()
    if len(out):
        lead = ["dimension", "value", "model"]
        out = out[lead + [c for c in out.columns if c not in lead]]
    return out


@router.get("/experiments/{exp_id}/metrics")
def get_metrics(exp_id: str, by: str = Query("model", pattern="^(model|cell|segment|horizon)$"),
                session: Session = Depends(get_session)):
    row, p, pts, _ = _results(session, exp_id)
    baseline = jloads(row.config).get("baseline", "seasonal_naive")
    df = result_cache.get((f"{p}|metrics|{by}", _stamp(p)), lambda: _metrics_by(pts, by, baseline))
    return {"experiment_id": exp_id, "by": by, "rows": records(df)}


@router.get("/experiments/{exp_id}/diagnostics")
def get_diagnostics(exp_id: str, segment: str | None = None, ensembles: bool = False,
                    session: Session = Depends(get_session)):
    """Error by horizon step / hour / weekday, interval calibration, ranks and win rates, per-cell
    errors, bias and the accuracy-runtime Pareto front, all from the stored forecast points.
    `ensembles=1` adds the post-hoc ensembles as extra models."""
    row, p, pts, status = _results(session, exp_id)
    try:
        parse_segment(segment)
    except ValueError as e:
        bad(str(e))
    cfg = jloads(row.config)
    baseline = cfg.get("baseline", "seasonal_naive")
    pts, status, _ = _maybe_ensembles(p, pts, status, baseline, ensembles)

    def build():
        sub = filter_segment(pts, segment)
        if len(sub) == 0:
            bad(f"no forecast points in segment {segment!r}", 404)
        return compute_diagnostics(sub, status, baseline, int(cfg.get("horizon", 24)))

    out = result_cache.get((f"{p}|diag|{segment}|ens={int(ensembles)}", _stamp(p)), build)
    return {"experiment_id": exp_id, "segment": segment or "all", "horizon": cfg.get("horizon"),
            "freq": cfg.get("freq", "h"), **out}


def _explain_status(row: Experiment) -> dict:
    summary = jloads(row.summary, None) if row.summary else None
    return (summary or {}).get("models") or {}


@router.get("/experiments/{exp_id}/explain")
def get_explain(exp_id: str, features: str | None = None, top: int = Query(20, ge=1, le=200),
                session: Session = Depends(get_session)):
    """Native tree explanations (LightGBM / XGBoost): gain and mean |SHAP| per feature, feature-group
    shares, SHAP dependence samples (top 3 features + `features`) and mean SHAP per group by hour.
    Experiments run before the artefacts existed return available=false and can_compute=true."""
    row = get_row(session, exp_id)
    d = exp_dir(exp_id)
    extra = split_csv(features) or []
    out = result_cache.get((f"{d}|explain|{top}|{','.join(extra)}|{row.finished}", X.summary_stamp(d)),
                           lambda: X.payload(d, _explain_status(row), top=top, extra=extra))
    return {"experiment_id": exp_id, "status": row.status, **out}


@router.post("/experiments/{exp_id}/explain")
def post_explain(exp_id: str, models: str | None = None, session: Session = Depends(get_session)):
    """Compute explanations after the fact for a finished experiment: each tree variant is refitted
    once at its last refit origin on the same inputs (no conformal CV) and re-predicts the folds that
    model served. Synchronous: a few seconds per variant on the quick demo."""
    row = get_row(session, exp_id)
    if row.status in ("queued", "running"):
        bad(f"experiment is {row.status}; wait until it finishes", 409)
    status = _explain_status(row)
    wanted = split_csv(models)
    done = [n for n, st in status.items() if st.get("model") in X.TREE_MODELS and st.get("status") == "done"]
    if wanted:
        unknown = sorted(set(wanted) - set(done))
        if unknown:
            bad(f"not finished tree-model variants of this experiment: {unknown}")
        done = wanted
    if not done:
        bad("this experiment has no finished LightGBM / XGBoost variant to explain")
    try:
        timing = X.explain_posthoc(jloads(row.config), exp_dir(exp_id), variants=done)
    except ValueError as e:
        bad(str(e))
    d = exp_dir(exp_id)
    out = X.payload(d, status)
    return {"experiment_id": exp_id, "status": row.status, "computed": timing, **out}


@router.get("/experiments/{exp_id}/origins")
def get_origins(exp_id: str, session: Session = Depends(get_session)):
    _, _, pts, _ = _results(session, exp_id)
    origins = sorted(pd.to_datetime(pts["origin"]).unique())
    return {"experiment_id": exp_id, "origins": [pd.Timestamp(o).isoformat() for o in origins],
            "models": sorted(map(str, pts["model"].astype(str).unique())),
            "cells": sorted(map(str, pts["unique_id"].astype(str).unique()))}


@router.get("/experiments/{exp_id}/forecasts")
def get_forecasts(exp_id: str, cell_id: str, model: str | None = None, origin: str | None = None,
                  history_days: int = Query(7, ge=0, le=60), session: Session = Depends(get_session)):
    row, _, pts, _ = _results(session, exp_id)
    cfg = jloads(row.config)
    sub = pts[pts["unique_id"].astype(str) == cell_id]
    if sub.empty:
        bad(f"cell {cell_id!r} is not part of this experiment", 404)
    models = split_csv(model)
    if models:
        unknown = sorted(set(models) - set(sub["model"].astype(str)))
        if unknown:
            bad(f"model(s) {unknown} not in this experiment", 404)
        sub = sub[sub["model"].astype(str).isin(models)]
    origins = sorted(pd.to_datetime(sub["origin"]).unique())
    try:
        o = pd.Timestamp(origin) if origin else pd.Timestamp(origins[-1])
    except Exception:  # noqa: BLE001
        bad("origin must be an ISO timestamp")
    sub = sub[pd.to_datetime(sub["origin"]) == o]
    if sub.empty:
        bad(f"no forecast for origin {o}; see /experiments/{exp_id}/origins", 404)
    out = {}
    for m, g in sub.groupby("model", observed=True):
        g = g.sort_values("ds")
        out[str(m)] = {"ds": g["ds"].dt.strftime("%Y-%m-%dT%H:%M:%S").tolist(),
                       **{c: clean(np.round(g[c].to_numpy(float), 4).tolist()) for c in ("p10", "p50", "p90")}}
    any_g = sub.sort_values("ds").drop_duplicates("ds")
    horizon_end = any_g["ds"].max()
    freq = cfg.get("freq", "h")
    target = cfg.get("target", "traffic_mb")
    hist = loaders.load_series(cfg["dataset_id"], freq, columns=[target], cells=[cell_id],
                               start=o - pd.Timedelta(days=history_days), end=horizon_end)
    hist = hist.sort_values("timestamp")
    return {"experiment_id": exp_id, "cell_id": cell_id, "origin": o.isoformat(), "target": target, "freq": freq,
            "origins": [pd.Timestamp(x).isoformat() for x in origins], "models": out,
            "actual": {"timestamp": hist["timestamp"].dt.strftime("%Y-%m-%dT%H:%M:%S").tolist(),
                       "y": clean(np.round(hist[target].to_numpy(float), 4).tolist())},
            "note": f"actual = dataset target from {history_days} days before the origin to the end of the horizon"}


# --------------------------------------------------------------------------- export

@router.get("/experiments/{exp_id}/export", response_model=None)
def export(exp_id: str, format: str = Query("csv", pattern="^(csv|html)$"), part: str = Query("bundle",
           pattern="^(bundle|forecasts)$"), session: Session = Depends(get_session)):
    row, p, pts, status = _results(session, exp_id)
    if format == "html":
        from ..reports.html_report import build_report
        d = exp_dir(exp_id)
        rep = d / "report.html"
        if not rep.exists() or rep.stat().st_mtime < (d / "forecasts.parquet").stat().st_mtime:
            rep = build_report(d, name=row.name)
        return Response(rep.read_text(encoding="utf-8"), media_type="text/html",
                        headers={"Content-Disposition": f'attachment; filename="{exp_id}_report.html"'})
    cfg = jloads(row.config)
    base = cfg.get("baseline", "seasonal_naive")
    if part == "forecasts":
        buf = io.StringIO()
        pts.to_csv(buf, index=False)
        return Response(buf.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{exp_id}_forecasts.csv"'})
    lb = leaderboard(pts, status, base, cfg.get("horizon", 24))
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("leaderboard.csv", lb.to_csv(index=False))
        z.writestr("covariate_gain.csv", covariate_gain(lb).to_csv(index=False))
        for by in ("segment", "horizon", "cell"):
            z.writestr(f"metrics_by_{by}.csv", _metrics_by(pts, by, base).to_csv(index=False))
        z.writestr("config.json", json.dumps(cfg, indent=2))
        cj = exp_dir(exp_id) / "config.json"
        if cj.exists():
            z.write(cj, "run_config.json")
    return Response(zbuf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{exp_id}_results.zip"'})
