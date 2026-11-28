"""Forecast mode: train on all data up to a cut-off and forecast the next H steps with bands.

Future covariates:
- calendar from config/calendar.yaml (Panel derives it from the dates);
- planned events from data/ground_truth/events.csv plus user-entered events;
- weather: Open-Meteo forecast API when the window is inside its range, else archive + noise
  ("simulated weather forecast"), else seasonal averages (see data/weather.py).
"""
from __future__ import annotations

import datetime as dt
import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from ..core.config import FREQS, settings
from ..data import loaders
from ..data.features import CovariateSpec, Panel, fill_missing
from ..data.weather import future_weather
from ..evaluation.backtest import DEFAULT_TRAIN_WINDOWS_WEEKS, library_versions
from ..models import registry
from ..models.base import sort_quantiles
from .alerts import compute_alerts, to_load


@dataclass
class ForecastConfig:
    model: str | None = None          # registry name, optionally with "+cov"; None -> best of latest experiment
    dataset_id: str = loaders.BUILTIN_ID
    target: str = "traffic_mb"
    horizon: int = 24
    freq: str = "h"
    cutoff: str | None = None         # last timestamp used for training; default: end of data
    threshold: float = 0.8
    cells: list[str] | None = None
    n_cells: int | None = None
    preset: str = "standard"
    missing: str = "seasonal"
    area_types: list[str] | None = None
    weather: str = "auto"             # auto | forecast_api | simulated
    model_chosen_automatically: bool | None = None
    events: list[dict] = field(default_factory=list)   # {cell_id, start, end, kind}
    seed: int = 42
    n_jobs: int | None = None

    @classmethod
    def from_dict(cls, d: dict) -> "ForecastConfig":
        base = cls()
        d = dict(d)
        if "threshold" not in d and "threshold_pct" in d:
            d["threshold"] = d["threshold_pct"]
        return cls(**{**asdict(base), **{k: v for k, v in d.items() if k in base.__dataclass_fields__}})


def default_model(dataset_id: str) -> str:
    """Best mean-rank model of the latest finished experiment on the dataset."""
    best, best_t = None, -1.0
    for root in (settings.experiments_dir, settings.storage_dir / "cli_runs"):
        if not root.exists():
            continue
        for d in root.iterdir():
            s, c = d / "summary.json", d / "config.json"
            if not (s.exists() and c.exists()):
                continue
            try:
                conf = json.loads(c.read_text(encoding="utf-8"))
                summ = json.loads(s.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                continue
            if conf.get("experiment", {}).get("dataset_id") != dataset_id or summ.get("status") != "done":
                continue
            if summ.get("best_model") and s.stat().st_mtime > best_t:
                best, best_t = summ["best_model"], s.stat().st_mtime
    return best or "seasonal_naive"


def _planned_events(ds_id: str, user: list[dict]) -> pd.DataFrame:
    ev = loaders.load_ground_truth(ds_id, "events")
    parts = [ev[["cell_id", "start", "end", "kind"]]] if ev is not None else []
    if user:
        u = pd.DataFrame(user)
        u["start"], u["end"] = pd.to_datetime(u["start"]), pd.to_datetime(u["end"])
        parts.append(u[["cell_id", "start", "end", "kind"]])
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=["cell_id", "start", "end", "kind"])


def run_forecast(cfg: ForecastConfig, out_dir: Path, progress=None) -> dict:
    t0 = time.perf_counter()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    progress = progress or (lambda e: None)
    meta = loaders.read_meta(cfg.dataset_id)
    name = cfg.model or default_model(cfg.dataset_id)
    use_exog = name.endswith("+cov")
    base = name[:-4] if use_exog else name
    info = registry.get_info(base)
    ok, why = registry.availability(base)
    if not ok:
        raise RuntimeError(f"model {base} unavailable: {why}")

    static_all = loaders.load_cells(cfg.dataset_id)
    from ..evaluation.backtest import ExperimentConfig, select_cells
    cells = select_cells(ExperimentConfig(cells=cfg.cells, area_types=cfg.area_types, n_cells=cfg.n_cells, seed=cfg.seed), static_all,
                         static_all["cell_id"].tolist() if static_all is not None else
                         loaders.load_series(cfg.dataset_id, columns=[]).cell_id.unique().tolist())
    static = static_all[static_all["cell_id"].isin(cells)].reset_index(drop=True) if static_all is not None else None
    spec = CovariateSpec() if use_exog else CovariateSpec.none()
    cols = set(meta.get("numeric_columns", [])) | set(meta.get("categorical_columns", []))
    need = [cfg.target] + [c for c in ["local_event", "temperature_c", "precip_mm"] + spec.past_only
                           if c in cols and c != cfg.target]
    series = loaders.load_series(cfg.dataset_id, cfg.freq, columns=need, cells=cells,
                                 end=pd.Timestamp(cfg.cutoff) if cfg.cutoff else None)
    alias, sec, per_day = FREQS[cfg.freq]
    last = series["timestamp"].max()
    fut_ds = pd.date_range(last + pd.Timedelta(seconds=sec), periods=cfg.horizon, freq=alias)
    progress({"type": "stage", "stage": "covariates"})

    # future covariates: planned events and weather
    fv = pd.MultiIndex.from_product([cells, fut_ds], names=["unique_id", "ds"]).to_frame(index=False)
    fv["local_event"] = "none"
    for _, e in _planned_events(cfg.dataset_id, cfg.events).iterrows():
        m = (fv["unique_id"] == str(e["cell_id"])) & (fv["ds"] >= e["start"]) & (fv["ds"] < e["end"])
        fv.loc[m, "local_event"] = e["kind"]
    weather_source = "not used"
    if {"temperature_c", "precip_mm"} <= set(series.columns):
        hist_w = series.rename(columns={"cell_id": "unique_id", "timestamp": "ds"})[
            ["unique_id", "ds", "temperature_c", "precip_mm"]].assign(unique_id=lambda d: d.unique_id.astype(str))
        full_w = loaders.load_series(cfg.dataset_id, cfg.freq, columns=["temperature_c", "precip_mm"], cells=cells,
                                     start=fut_ds[0], end=fut_ds[-1])
        if len(full_w):  # cut-off inside the data: archive values exist for the "future"
            full_w = full_w.rename(columns={"cell_id": "unique_id", "timestamp": "ds"}).assign(
                unique_id=lambda d: d.unique_id.astype(str))
            hist_w = pd.concat([hist_w, full_w], ignore_index=True)
        w, weather_source = future_weather(static, fut_ds, hist_w, np.random.default_rng(cfg.seed),
                                           use_api=cfg.weather != "simulated")
        fv = fv.merge(w, on=["unique_id", "ds"], how="left")

    panel = Panel(series, cfg.target, cfg.freq, cfg.horizon, spec, static, extend_steps=cfg.horizon,
                  future_values=fv, seed=cfg.seed, simulate_weather=False)
    origin = fut_ds[0]
    fam_key = "prophet" if base == "prophet" else info.family
    weeks = DEFAULT_TRAIN_WINDOWS_WEEKS.get(fam_key)
    wsteps = 512 if info.family == "foundation" else (None if not weeks else weeks * 7 * per_day)
    hist = panel.history(origin, wsteps)
    hist = hist if use_exog else hist[["unique_id", "ds", "y"]]
    hist = fill_missing(hist, cfg.missing if cfg.missing != "none" else "linear", cfg.freq)
    mcfg = {"freq": cfg.freq, "freq_alias": alias, "h": cfg.horizon, "season_length": 7 * per_day,
            "daily_season": max(per_day, 1), "use_exog": use_exog, "spec": spec, "seed": cfg.seed,
            "n_jobs": cfg.n_jobs or settings.n_jobs, "step_seconds": sec, "context": wsteps}
    model = registry.create(base, cfg.preset)
    model.cfg = mcfg
    progress({"type": "stage", "stage": "fit"})
    tf = time.perf_counter()
    model.fit(hist, panel.static if use_exog else None, dict(mcfg))
    fit_time = time.perf_counter() - tf
    fut = panel.future_exog(origin)
    fut = fut if use_exog else fut[["unique_id", "ds"]]
    progress({"type": "stage", "stage": "predict"})
    tp = time.perf_counter()
    fc = model.predict(cfg.horizon, fut.copy(), history=hist)
    pred_time = time.perf_counter() - tp
    fc["unique_id"] = fc["unique_id"].astype(str)
    fc["ds"] = pd.to_datetime(fc["ds"])
    fc = sort_quantiles(fc)
    if (hist["y"].dropna() >= 0).all():
        fc[["p10", "p50", "p90"]] = fc[["p10", "p50", "p90"]].clip(lower=0)
    fc["origin"], fc["model"] = origin, name

    # actuals when the cut-off is inside the data (lets you check a past forecast)
    act = loaders.load_series(cfg.dataset_id, cfg.freq, columns=[cfg.target], cells=cells,
                              start=fut_ds[0], end=fut_ds[-1])
    if len(act):
        act = act.rename(columns={"cell_id": "unique_id", "timestamp": "ds", cfg.target: "y"})
        fc = fc.merge(act.assign(unique_id=act.unique_id.astype(str)), on=["unique_id", "ds"], how="left")

    alerts = pd.DataFrame()
    if static is not None and ("capacity_mbps" in static.columns or cfg.target == "load_pct"):
        cap = static.assign(cell_id=static.cell_id.astype(str)).set_index("cell_id")["capacity_mbps"]
        fc = to_load(fc, cap, sec, cfg.target)
        alerts, fc = compute_alerts(fc, cfg.threshold, static)
        alerts.to_csv(out_dir / "alerts.csv", index=False)
    fc.to_parquet(out_dir / "forecast.parquet", index=False)
    summary = {
        "status": "done", "model": name, "horizon": cfg.horizon, "freq": cfg.freq,
        "origin": str(origin), "last_training_timestamp": str(last), "n_cells": len(cells),
        "threshold": cfg.threshold, "n_alerts": int(alerts["alert"].sum()) if len(alerts) else 0,
        "weather_source": weather_source, "fit_time": round(fit_time, 2), "predict_time": round(pred_time, 2),
        "runtime_sec": round(time.perf_counter() - t0, 1), "train_window": "full history" if wsteps is None else f"last {wsteps} steps",
        "model_chosen_automatically": bool(cfg.model is None or cfg.model_chosen_automatically),
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (out_dir / "config.json").write_text(json.dumps({"forecast": asdict(cfg), "library_versions": library_versions(),
                                                    "created": dt.datetime.now().isoformat(timespec="seconds")},
                                                   indent=2, default=str), encoding="utf-8")
    return summary
