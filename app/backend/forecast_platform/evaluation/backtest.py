"""Backtest engine: same inputs, same folds and same metrics for every model.

The engine owns the splits, the leakage-safe inputs (data.features.Panel) and the metrics.
Models only ever receive `history` (ds < origin) and `future_exog` (no target).
A model that fails is recorded as failed with its error; the other models continue.
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import platform
import time
import traceback
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np
import pandas as pd
import yaml

from ..core.config import FREQS, season_length, settings
from ..data import loaders
from ..data.features import CovariateSpec, Panel, fill_missing, seasonal_naive_scale
from ..models import registry
from ..models.base import sort_quantiles
from . import explain as X
from . import metrics as M
from .segments import annotate
from .significance import dm_against_baseline
from .splits import check_no_overlap, make_folds, normalise_window_end

LOCKED_TEST_START = "2026-10-01"  # October 2026 on the built-in dataset: final evaluation only
DEFAULT_TRAIN_WINDOWS_WEEKS = {"baseline": 8, "statistical": 8, "prophet": 8,
                               "machine_learning": None, "deep_learning": None}
DEFAULT_FOUNDATION_CONTEXT = 512
SCALE_WINDOW_WEEKS = 8


@dataclass
class ExperimentConfig:
    name: str = "experiment"
    dataset_id: str = loaders.BUILTIN_ID
    target: str = "traffic_mb"
    cells: list[str] | None = None
    area_types: list[str] | None = None
    n_cells: int | None = None
    freq: str = "h"
    horizon: int = 24
    train_start: str | None = "2025-11-01"
    eval_start: str = "2026-09-03"
    eval_end: str = "2026-09-30"
    validation_start: str = "2026-08-20"
    validation_end: str = "2026-09-02"
    step: int = 24            # steps between origins
    refit_every: int = 168    # steps between refits
    models: list[str] = field(default_factory=lambda: ["seasonal_naive"])
    preset: str = "standard"  # parameter preset of each model: fast | standard
    model_params: dict = field(default_factory=dict)   # model -> overrides
    covariates: dict = field(default_factory=lambda: {"use": True, "study": True, "spec": None})
    missing: str = "seasonal"  # none | linear | seasonal
    train_windows_weeks: dict = field(default_factory=lambda: dict(DEFAULT_TRAIN_WINDOWS_WEEKS))
    foundation_context: int = DEFAULT_FOUNDATION_CONTEXT
    final_evaluation: bool = False
    baseline: str = "seasonal_naive"
    seed: int = 42
    n_jobs: int | None = None

    @classmethod
    def from_dict(cls, d: dict) -> "ExperimentConfig":
        base = cls()
        known = {k: v for k, v in d.items() if k in base.__dataclass_fields__}
        cfg = cls(**{**asdict(base), **known})
        cov = {"use": True, "study": True, "spec": None}
        cov.update(d.get("covariates") or {})
        cfg.covariates = cov
        tw = dict(DEFAULT_TRAIN_WINDOWS_WEEKS)
        tw.update(d.get("train_windows_weeks") or {})
        cfg.train_windows_weeks = tw
        return cfg

    @classmethod
    def from_yaml(cls, path) -> "ExperimentConfig":
        return cls.from_dict(yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {})

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Variant:
    name: str          # display name, e.g. "lightgbm+cov"
    model: str         # registry name
    use_exog: bool
    family: str


ProgressFn = Callable[[dict], None]


class Cancelled(RuntimeError):
    pass


# --------------------------------------------------------------------------- helpers

def select_cells(cfg: ExperimentConfig, static: pd.DataFrame | None, all_cells: list[str]) -> list[str]:
    cells = sorted(map(str, all_cells))
    if cfg.cells:
        missing = sorted(set(cfg.cells) - set(cells))
        if missing:
            raise ValueError(f"unknown cells: {missing[:5]}")
        cells = sorted(cfg.cells)
    if cfg.area_types and static is not None:
        keep = set(static.loc[static["area_type"].astype(str).isin(cfg.area_types), "cell_id"].astype(str))
        cells = [c for c in cells if c in keep]
    if cfg.n_cells and cfg.n_cells < len(cells):
        rng = np.random.default_rng(cfg.seed)
        if static is not None and "area_type" in static.columns:
            # stratified by area_type, proportional, deterministic
            s = static[static["cell_id"].astype(str).isin(cells)].copy()
            s["cell_id"] = s["cell_id"].astype(str)
            groups = {a: sorted(g["cell_id"]) for a, g in s.groupby("area_type", observed=True)}
            total = sum(len(v) for v in groups.values())
            quota = {a: max(1, round(cfg.n_cells * len(v) / total)) for a, v in groups.items()}
            while sum(quota.values()) > cfg.n_cells:
                a = max(quota, key=lambda k: quota[k])
                quota[a] -= 1
            while sum(quota.values()) < cfg.n_cells:
                a = max(groups, key=lambda k: len(groups[k]) - quota[k])
                quota[a] += 1
            picked = []
            for a, v in sorted(groups.items()):
                picked += list(rng.choice(v, size=min(quota[a], len(v)), replace=False))
            cells = sorted(picked)
        else:
            cells = sorted(rng.choice(cells, size=cfg.n_cells, replace=False))
    if not cells:
        raise ValueError("no cells selected")
    return cells


def build_variants(cfg: ExperimentConfig) -> list[Variant]:
    out = []
    cov = cfg.covariates or {}
    for m in cfg.models:
        if m not in registry.REGISTRY:
            out.append(Variant(m, m, False, "unknown"))
            continue
        info = registry.get_info(m)
        if info.supports_exog and cov.get("use"):
            if cov.get("study"):
                out.append(Variant(m, m, False, info.family))
            out.append(Variant(f"{m}+cov", m, True, info.family))
        else:
            out.append(Variant(m, m, False, info.family))
    return out


def window_steps(cfg: ExperimentConfig, family: str, model: str) -> int | None:
    per_day = FREQS[cfg.freq][2]
    if family == "foundation":
        return int(cfg.foundation_context)
    key = "prophet" if model == "prophet" else family
    weeks = cfg.train_windows_weeks.get(key, DEFAULT_TRAIN_WINDOWS_WEEKS.get(key))
    return None if weeks in (None, 0) else int(weeks * 7 * per_day)


def library_versions() -> dict:
    import importlib.metadata as md
    out = {"python": platform.python_version()}
    for p in ["numpy", "pandas", "pyarrow", "statsforecast", "mlforecast", "neuralforecast", "lightgbm",
              "xgboost", "prophet", "torch", "chronos-forecasting", "scipy", "fastapi"]:
        try:
            out[p] = md.version(p)
        except md.PackageNotFoundError:
            out[p] = None
    return out


def validate_window(cfg: ExperimentConfig, meta: dict) -> None:
    data_end = pd.Timestamp(meta["end"])
    data_start = pd.Timestamp(meta["start"])
    es, ee = pd.Timestamp(cfg.eval_start), normalise_window_end(cfg.eval_end, cfg.freq)
    if ee < es:
        raise ValueError("evaluation end is before its start")
    if es <= data_start or ee > data_end + pd.Timedelta(hours=23):
        raise ValueError(f"evaluation window {es}..{ee} is outside the data ({data_start}..{data_end})")
    if meta.get("kind") == "builtin" and ee >= pd.Timestamp(LOCKED_TEST_START) and not cfg.final_evaluation:
        raise ValueError("the evaluation window reaches into October 2026, the locked final test. "
                         "Tick 'final evaluation' to use it (run it only once).")


# --------------------------------------------------------------------------- engine

@dataclass
class RunInputs:
    meta: dict
    cells: list[str]
    static: pd.DataFrame | None
    spec: CovariateSpec
    panel: Panel
    folds: list
    n_refits: int
    data_hash: str | None


def prepare_inputs(cfg: ExperimentConfig, log: Callable[[str], None] = lambda m: None) -> RunInputs:
    """Cells, covariate spec, leakage-safe panel and folds of an experiment (shared by the backtest
    and the post-hoc explanations, so both see exactly the same inputs)."""
    meta = loaders.read_meta(cfg.dataset_id)
    validate_window(cfg, meta)
    static_all = loaders.load_cells(cfg.dataset_id)
    all_cells = static_all["cell_id"].tolist() if static_all is not None else \
        loaders.load_series(cfg.dataset_id, columns=[]).cell_id.unique().tolist()
    cells = select_cells(cfg, static_all, all_cells)
    static = static_all[static_all["cell_id"].isin(cells)].reset_index(drop=True) if static_all is not None else None

    cov = cfg.covariates or {}
    spec = CovariateSpec.from_dict(cov.get("spec")) if cov.get("use") else CovariateSpec.none()
    spec.lags(cfg.horizon)  # raises if a past-only lag would leak
    available_cols = set(meta.get("numeric_columns", [])) | set(meta.get("categorical_columns", []))
    if cfg.target not in available_cols:
        raise ValueError(f"target {cfg.target} not in dataset columns")
    need = [cfg.target] + [c for c in ["local_event", "temperature_c", "precip_mm"] + list(spec.past_only)
                           if c in available_cols and c != cfg.target]
    log(f"loading {len(cells)} cells at freq {cfg.freq}")
    series = loaders.load_series(cfg.dataset_id, cfg.freq, columns=need, cells=cells,
                                 start=cfg.train_start, end=None)
    data_hash = meta.get("source_hash") or loaders.file_hash(loaders.series_path(meta))
    panel = Panel(series, cfg.target, cfg.freq, cfg.horizon, spec, static, seed=cfg.seed)
    del series
    ee = normalise_window_end(cfg.eval_end, cfg.freq)
    folds = make_folds(cfg.eval_start, ee, cfg.freq, cfg.horizon, cfg.step, cfg.refit_every,
                       data_end=panel.last_observed)
    check_no_overlap(folds)
    n_refits = sum(f.refit for f in folds)
    log(f"{len(folds)} origins from {folds[0].origin} to {folds[-1].origin}, {n_refits} refits")

    return RunInputs(meta, cells, static, spec, panel, folds, n_refits, data_hash)


def model_config(cfg: ExperimentConfig, v: Variant, spec: CovariateSpec, wsteps: int | None, n_jobs: int) -> dict:
    return {"freq": cfg.freq, "freq_alias": FREQS[cfg.freq][0], "h": cfg.horizon,
            "season_length": season_length(cfg.freq, "weekly"), "daily_season": season_length(cfg.freq, "daily"),
            "use_exog": v.use_exog, "spec": spec, "seed": cfg.seed, "n_jobs": n_jobs,
            "step_seconds": FREQS[cfg.freq][1], "context": wsteps}


def fold_history(panel: Panel, origin, cfg: ExperimentConfig, v: Variant, wsteps: int | None,
                 handles_nan: bool) -> pd.DataFrame:
    hist = panel.history(origin, wsteps)
    cols = list(hist.columns) if v.use_exog else ["unique_id", "ds", "y"]
    hist = hist[cols]
    if cfg.missing != "none":
        hist = fill_missing(hist, cfg.missing, cfg.freq)
    elif not handles_nan:
        hist = fill_missing(hist, "linear", cfg.freq)  # model cannot take NaN targets
    return hist



def run_experiment(cfg: ExperimentConfig, out_dir: Path, progress: ProgressFn | None = None,
                   should_cancel: Callable[[], bool] | None = None,
                   log: Callable[[str], None] | None = None) -> dict:
    t_start = time.perf_counter()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    progress = progress or (lambda e: None)
    should_cancel = should_cancel or (lambda: False)
    logs: list[str] = []

    def _log(msg: str) -> None:
        line = f"{dt.datetime.now():%H:%M:%S} {msg}"
        logs.append(line)
        if log:
            log(line)

    inp = prepare_inputs(cfg, _log)
    meta, cells, static, spec, panel = inp.meta, inp.cells, inp.static, inp.spec, inp.panel
    folds, n_refits, data_hash = inp.folds, inp.n_refits, inp.data_hash
    m_season = season_length(cfg.freq, "weekly")
    per_day = FREQS[cfg.freq][2]
    scales = {}
    for f in folds:
        hist = panel.history(f.origin, SCALE_WINDOW_WEEKS * 7 * per_day + m_season)
        scales[f.origin] = seasonal_naive_scale(hist, m_season)

    # a target that is never negative in the data gets forecasts clipped at 0 (same rule for all models)
    nonneg = bool((panel.df["y"].dropna() >= 0).all())
    variants = build_variants(cfg)
    # the baseline is always included, so skill and MASE comparisons exist
    if cfg.baseline not in [v.model for v in variants]:
        variants.insert(0, Variant(cfg.baseline, cfg.baseline, False, "baseline"))
    n_jobs = cfg.n_jobs or settings.n_jobs
    status: dict[str, dict] = {v.name: {"model": v.model, "family": v.family, "use_exog": v.use_exog,
                                        "status": "pending", "error": None, "fit_time": 0.0,
                                        "predict_time": 0.0, "n_fits": 0, "folds_done": 0,
                                        "n_folds": len(folds)} for v in variants}
    progress({"type": "start", "variants": [v.name for v in variants], "n_folds": len(folds)})
    all_preds = []
    actual_cache = {f.origin: panel.actuals(f.origin) for f in folds}
    fut_cache: dict = {}
    explained: dict = {}

    for v in variants:
        st = status[v.name]
        if v.model not in registry.REGISTRY:
            st.update(status="skipped", error="model is not registered in models/registry.py")
            _log(f"{v.name}: skipped (not registered)")
            progress({"type": "variant", "variant": v.name, **st})
            continue
        ok, reason = registry.availability(v.model)
        if not ok:
            st.update(status="skipped", error=f"library unavailable: {reason}")
            _log(f"{v.name}: skipped ({reason})")
            progress({"type": "variant", "variant": v.name, **st})
            continue
        wsteps = window_steps(cfg, v.family, v.model)
        st["train_window"] = "full history" if wsteps is None else (
            f"last {wsteps} steps" if v.family == "foundation" else f"last {wsteps // (7 * per_day)} weeks")
        mcfg = model_config(cfg, v, spec, wsteps, n_jobs)
        st["status"] = "running"
        progress({"type": "variant", "variant": v.name, **st})
        _log(f"{v.name}: start ({st['train_window']})")
        model = None
        rec = None  # explainability recorder (tree models only)
        preds = []
        handles_nan = _handles_nan(v.model)
        if cfg.missing == "none" and not handles_nan:
            st["missing_note"] = "NaN targets linearly interpolated (model cannot take NaN)"
        try:
            for i, f in enumerate(folds):
                if should_cancel():
                    raise Cancelled()
                hist = fold_history(panel, f.origin, cfg, v, wsteps, handles_nan)
                if model is None or f.refit:
                    model = registry.create(v.model, cfg.preset, cfg.model_params.get(v.model))
                    model.cfg = mcfg
                    t0 = time.perf_counter()
                    model.fit(hist, panel.static if v.use_exog else None, dict(mcfg))
                    st["fit_time"] += time.perf_counter() - t0
                    st["n_fits"] += 1
                    if X.supports(model):
                        try:
                            rec = rec or X.Recorder(v.name, v.model, v.use_exog, cfg.seed)
                            rec.on_fit(model, f.origin)
                        except Exception as e:  # noqa: BLE001 - explanations never fail a model
                            _log(f"{v.name}: explanations disabled ({type(e).__name__}: {e})")
                            rec, model.capture_features = None, False
                key = (f.origin, v.use_exog)
                if key not in fut_cache:
                    fut_cache[key] = panel.future_exog(f.origin) if v.use_exog else \
                        panel.future_exog(f.origin)[["unique_id", "ds"]]
                fut = fut_cache[key]
                t0 = time.perf_counter()
                p = model.predict(cfg.horizon, fut.copy(), (0.1, 0.5, 0.9), history=hist)
                st["predict_time"] += time.perf_counter() - t0
                p = _check_output(p, fut, v.name)
                if nonneg:
                    p[["p10", "p50", "p90"]] = p[["p10", "p50", "p90"]].clip(lower=0.0)
                p["origin"] = f.origin
                p["model"] = v.name
                preds.append(p)
                st["folds_done"] = i + 1
                progress({"type": "fold", "variant": v.name, "fold": i + 1, "n_folds": len(folds),
                          "origin": str(f.origin), "fit_time": st["fit_time"], "predict_time": st["predict_time"]})
            st["status"] = "done"
            all_preds += preds
            if rec is not None:
                try:
                    explained[v.name] = rec.finish(model)
                    st["explain_time"] = explained[v.name][0]["explain_sec"]
                except Exception as e:  # noqa: BLE001
                    _log(f"{v.name}: explanations failed ({type(e).__name__}: {e})")
            _log(f"{v.name}: done, fit {st['fit_time']:.1f}s, predict {st['predict_time']:.1f}s")
        except Cancelled:
            st["status"] = "cancelled"
            _log(f"{v.name}: cancelled")
            progress({"type": "variant", "variant": v.name, **st})
            break
        except Exception as e:  # noqa: BLE001
            st["status"] = "failed"
            st["error"] = f"{type(e).__name__}: {e}"
            st["traceback"] = traceback.format_exc(limit=8)
            _log(f"{v.name}: FAILED {st['error']}")
        progress({"type": "variant", "variant": v.name, **st})

    cancelled = any(s["status"] == "cancelled" for s in status.values())
    for s in status.values():
        if s["status"] in ("pending", "running"):
            s["status"] = "cancelled" if cancelled else s["status"]

    # ---------------------------------------------------------------- points and metrics
    if all_preds:
        pts = pd.concat(all_preds, ignore_index=True)
        act = pd.concat([a.assign(origin=o) for o, a in actual_cache.items()], ignore_index=True)
        pts = pts.merge(act, on=["unique_id", "ds", "origin"], how="left")
        sc = pd.concat([s.rename("scale").reset_index().assign(origin=o) for o, s in scales.items()],
                       ignore_index=True)
        pts = pts.merge(sc, on=["unique_id", "origin"], how="left")
        ev = panel.df[["unique_id", "ds", "local_event"]] if "local_event" in panel.df else None
        if ev is not None:
            pts = pts.merge(ev, on=["unique_id", "ds"], how="left")
        anomalies = loaders.load_ground_truth(cfg.dataset_id, "anomalies")
        pts = annotate(pts, FREQS[cfg.freq][1], panel.static if panel.static is not None else
                       (static.rename(columns={"cell_id": "unique_id"}) if static is not None else None),
                       pts["local_event"] if "local_event" in pts else None, anomalies)
        pts = pts.drop(columns=[c for c in ["local_event"] if c in pts.columns])
        pts["model"] = pts["model"].astype("category")
        pts.to_parquet(out_dir / "forecasts.parquet", index=False)
    else:
        pts = pd.DataFrame()

    if explained:
        try:
            X.write(out_dir, explained, source="backtest")
        except Exception as e:  # noqa: BLE001
            _log(f"writing explanations failed ({type(e).__name__}: {e})")
    lb = leaderboard(pts, status, cfg.baseline, cfg.horizon) if len(pts) else pd.DataFrame()
    if len(lb):
        lb.to_csv(out_dir / "leaderboard.csv", index=False)
    runtime = time.perf_counter() - t_start
    summary = {
        "status": "cancelled" if cancelled else "done",
        "runtime_sec": round(runtime, 1),
        "n_cells": len(cells), "cells": cells, "n_origins": len(folds), "n_refits": n_refits,
        "first_origin": str(folds[0].origin), "last_origin": str(folds[-1].origin),
        "models": status,
        "best_model": _best(lb, cfg.baseline),
        "beats_baseline": [r["model"] for r in lb.to_dict("records")
                           if r["model"] != cfg.baseline and r.get("skill", 0) > 0] if len(lb) else [],
        "covariate_gain": covariate_gain(lb).to_dict("records") if len(lb) else [],
    }
    full_config = {
        "experiment": cfg.to_dict(), "covariate_spec": spec.to_dict(), "seeds": {"global": cfg.seed},
        "library_versions": library_versions(), "data_file_hash": data_hash,
        "dataset": {k: meta.get(k) for k in ("id", "name", "kind", "start", "end", "base_freq")},
        "created": dt.datetime.now().isoformat(timespec="seconds"),
        "locked_final_test_used": bool(cfg.final_evaluation),
    }
    (out_dir / "config.json").write_text(json.dumps(full_config, indent=2, default=str), encoding="utf-8")
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2, default=_json_default), encoding="utf-8")
    (out_dir / "logs.txt").write_text("\n".join(logs), encoding="utf-8")
    progress({"type": "end", "status": summary["status"]})
    return summary


def _handles_nan(model: str) -> bool:
    try:
        mod = __import__(registry.get_info(model).module, fromlist=["x"])
        return bool(getattr(getattr(mod, registry.get_info(model).cls), "handles_nan", False))
    except Exception:  # noqa: BLE001
        return False


def _check_output(p: pd.DataFrame, fut: pd.DataFrame, name: str) -> pd.DataFrame:
    need = {"unique_id", "ds", "p10", "p50", "p90"}
    if not need <= set(p.columns):
        raise ValueError(f"{name} returned columns {list(p.columns)}; expected {sorted(need)}")
    p = p[list(need)].copy()
    p["unique_id"] = p["unique_id"].astype(str)
    p["ds"] = pd.to_datetime(p["ds"]).astype("datetime64[ns]")
    grid = fut[["unique_id", "ds"]].assign(unique_id=lambda d: d["unique_id"].astype(str))
    p = grid.merge(p, on=["unique_id", "ds"], how="left")
    bad = p[["p10", "p50", "p90"]].isna().any(axis=1).mean()
    if bad > 0:
        raise ValueError(f"{name} returned {bad:.1%} missing forecasts for the horizon grid")
    return sort_quantiles(p)


def _json_default(o):
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    if isinstance(o, (pd.Timestamp, dt.datetime)):
        return str(o)
    if isinstance(o, CovariateSpec):
        return o.to_dict()
    return str(o)


def _best(lb: pd.DataFrame, baseline: str) -> str | None:
    if lb is None or lb.empty or "mean_rank" not in lb:
        return None
    ok = lb[lb["status"] == "done"] if "status" in lb else lb
    return None if ok.empty else str(ok.sort_values("mean_rank").iloc[0]["model"])


def leaderboard(points: pd.DataFrame, status: dict, baseline: str, h: int,
                segment_filter: Callable[[pd.DataFrame], pd.DataFrame] | None = None) -> pd.DataFrame:
    pts = segment_filter(points) if segment_filter else points
    lb = M.evaluate(pts, baseline) if len(pts) else pd.DataFrame(columns=["model"])
    if len(pts):
        dm = dm_against_baseline(pts, baseline, h)
        lb = lb.merge(dm, on="model", how="left")
    rows = []
    for name, st in status.items():
        r = {"model": name, "base_model": st["model"], "family": st["family"], "covariates": st["use_exog"],
             "status": st["status"], "error": st.get("error"), "fit_time": round(st["fit_time"], 2),
             "predict_time": round(st["predict_time"], 2), "n_fits": st["n_fits"],
             "train_window": st.get("train_window")}
        rows.append(r)
    stat = pd.DataFrame(rows)
    out = stat.merge(lb, on="model", how="left")
    out["beats_baseline"] = out.get("skill", pd.Series(np.nan, index=out.index)) > 0
    out["is_baseline"] = out["model"] == baseline
    return out.sort_values(["mase"], na_position="last").reset_index(drop=True)


def covariate_gain(lb: pd.DataFrame) -> pd.DataFrame:
    """MASE of each covariate-capable model without and with covariates."""
    rows = []
    if lb is None or lb.empty:
        return pd.DataFrame(rows)
    by = lb.set_index("model")
    for m in lb["model"]:
        if m.endswith("+cov") and m[:-4] in by.index:
            u, c = by.loc[m[:-4], "mase"], by.loc[m, "mase"]
            rows.append({"model": m[:-4], "mase_univariate": u, "mase_covariates": c,
                         "gain": (u - c) if pd.notna(u) and pd.notna(c) else np.nan,
                         "gain_pct": (1 - c / u) * 100 if pd.notna(u) and pd.notna(c) and u else np.nan})
    return pd.DataFrame(rows)
