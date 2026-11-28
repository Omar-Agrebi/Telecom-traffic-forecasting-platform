"""Explainability artefacts for the global tree models (LightGBM / XGBoost).

During the backtest the engine asks each tree model to keep the feature rows its booster saw at
predict time (recursive forecasting: one row per cell and step). After the variant's last fold:

- gain importance is read from every fitted booster (one entry per refit, "gain_per_fit");
- native TreeSHAP contributions (LightGBM `pred_contrib=True`, XGBoost `pred_contribs=True`) are
  computed with the last fitted booster on a seeded sample of up to SAMPLE_ROWS of the rows it
  predicted (every fold since the last refit), so no extra library (shap) is needed.

Files, in <experiment dir>/explain/:

- explain.json: {"version", "created", "source": "backtest" | "posthoc", "models": {variant: info}}
  where info has features, groups (feature -> group), gain_per_fit, gain_mean, mean_abs_shap,
  mean_shap, base_value, n_rows, n_captured, fit_origin, sample_start/end, explain_sec, sample_file;
- <variant slug>.parquet: the SHAP sample, columns unique_id, ds, "x::<feature>" (feature value,
  categoricals as text) and "shap::<feature>" (float32).

Units: the target is standardised per cell (LocalStandardScaler) before the boosters see it, so
SHAP values and the target-lag feature values are in per-cell standard deviations of the target.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import time
from pathlib import Path

import numpy as np
import pandas as pd

from ..data.features import FORECASTABLE, STATIC_CATEGORICAL, STATIC_NUMERIC

VERSION = 1
DIRNAME = "explain"
SUMMARY = "explain.json"
SAMPLE_ROWS = 5000
TREE_MODELS = ("lightgbm", "xgboost")
GROUPS = ["target_lags", "rolling", "calendar", "special_days", "weather", "past_covariates", "static", "other"]
CALENDAR = {"hour", "dayofweek", "minute", "day", "month", "week", "dayofyear", "is_weekend"}
SPECIAL = {"special_day", "period", "local_event"}
UNIT_NOTE = ("SHAP values are in per-cell standard deviations of the target (the boosters learn a "
             "per-cell standardised target); target-lag feature values use the same scale.")


def feature_group(f: str) -> str:
    if re.fullmatch(r"lag\d+", f):
        return "target_lags"
    if "rolling" in f or f.startswith(("expanding", "exponentially_weighted", "ewm")):
        return "rolling"
    if f in CALENDAR:
        return "calendar"
    if f in SPECIAL:
        return "special_days"
    if f in FORECASTABLE or f.startswith(("temperature", "precip")):
        return "weather"
    if re.fullmatch(r".+_lag\d+", f):
        return "past_covariates"
    if f in STATIC_NUMERIC or f in STATIC_CATEGORICAL:
        return "static"
    return "other"


def supports(model) -> bool:
    return callable(getattr(model, "shap_values", None)) and hasattr(model, "capture_features")


def slug(variant: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", variant).strip("_")


class Recorder:
    """Collects gain per fit and, at the end, the SHAP sample of one variant."""

    def __init__(self, variant: str, base_model: str, use_exog: bool, seed: int = 42):
        self.variant, self.base_model, self.use_exog, self.seed = variant, base_model, use_exog, seed
        self.features: list[str] | None = None
        self.gains: list[dict] = []
        self.seconds = 0.0

    def on_fit(self, model, origin) -> None:
        t0 = time.perf_counter()
        model.capture_features = True
        feats = model.feature_names()
        if self.features is not None and feats != self.features:
            self.gains = []  # features changed between refits: keep only the latest layout
        self.features = feats
        self.gains.append({"origin": str(origin), "gain": [float(g) for g in model.gain_importance()]})
        self.seconds += time.perf_counter() - t0

    def finish(self, model) -> tuple[dict, pd.DataFrame | None]:
        t0 = time.perf_counter()
        feats = model.feature_names()
        X = model.captured_rows()
        gain = np.array([g["gain"] for g in self.gains], dtype=float) if self.gains else np.zeros((1, len(feats)))
        info = {"model": self.base_model, "use_exog": self.use_exog, "features": feats,
                "groups": {f: feature_group(f) for f in feats}, "gain_per_fit": self.gains,
                "gain_mean": gain.mean(axis=0).tolist(), "n_fits": len(self.gains),
                "fit_origin": self.gains[-1]["origin"] if self.gains else None,
                "mean_abs_shap": None, "mean_shap": None, "base_value": None,
                "n_rows": 0, "n_captured": 0 if X is None else int(len(X))}
        sample = None
        if X is not None and len(X):
            rng = np.random.default_rng(self.seed)
            n = min(SAMPLE_ROWS, len(X))
            idx = np.sort(rng.choice(len(X), size=n, replace=False))
            Xs = X.iloc[idx].reset_index(drop=True)
            sv = model.shap_values(Xs)
            contrib = sv[:, :len(feats)]
            info.update(mean_abs_shap=np.abs(contrib).mean(axis=0).tolist(), mean_shap=contrib.mean(axis=0).tolist(),
                        base_value=float(sv[:, -1].mean()), n_rows=int(n),
                        sample_start=str(pd.Timestamp(Xs["ds"].min())), sample_end=str(pd.Timestamp(Xs["ds"].max())))
            cols = {"unique_id": Xs["unique_id"].astype(str).to_numpy(),
                    "ds": pd.to_datetime(Xs["ds"]).astype("datetime64[ns]").to_numpy()}
            for j, f in enumerate(feats):
                x = Xs[f]
                if isinstance(x.dtype, pd.CategoricalDtype) or not pd.api.types.is_numeric_dtype(x):
                    cols[f"x::{f}"] = x.astype(str).to_numpy()
                else:
                    cols[f"x::{f}"] = x.to_numpy(dtype="float32")
                cols[f"shap::{f}"] = contrib[:, j].astype("float32")
            sample = pd.DataFrame(cols)
        model.captured = []  # free the rows
        self.seconds += time.perf_counter() - t0
        info["explain_sec"] = round(self.seconds, 3)
        return info, sample


def write(out_dir: Path, results: dict[str, tuple[dict, pd.DataFrame | None]], source: str = "backtest",
          merge: bool = False) -> Path | None:
    if not results:
        return None
    d = Path(out_dir) / DIRNAME
    d.mkdir(parents=True, exist_ok=True)
    old = read_summary(out_dir) if merge else None
    models = dict((old or {}).get("models", {}))
    for v, (info, sample) in results.items():
        info = dict(info, source=source)
        if sample is not None:
            name = f"{slug(v)}.parquet"
            sample.to_parquet(d / name, index=False)
            info["sample_file"] = name
        else:
            info["sample_file"] = None
        models[v] = info
    doc = {"version": VERSION, "created": dt.datetime.now().isoformat(timespec="seconds"), "source": source,
           "unit_note": UNIT_NOTE, "models": models}
    p = d / SUMMARY
    p.write_text(json.dumps(doc, indent=1, default=str), encoding="utf-8")
    return p


def read_summary(out_dir: Path) -> dict | None:
    p = Path(out_dir) / DIRNAME / SUMMARY
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def summary_stamp(out_dir: Path) -> int:
    p = Path(out_dir) / DIRNAME / SUMMARY
    return p.stat().st_mtime_ns if p.exists() else 0


def load_sample(out_dir: Path, info: dict) -> pd.DataFrame | None:
    name = info.get("sample_file")
    if not name:
        return None
    p = Path(out_dir) / DIRNAME / name
    return pd.read_parquet(p) if p.exists() else None


# --------------------------------------------------------------------------- payload for the API

def _share(a: np.ndarray) -> np.ndarray:
    tot = float(np.nansum(a))
    return a / tot if tot > 0 else np.zeros_like(a)


def _dependence(sample: pd.DataFrame, f: str, group: str, max_points: int, seed: int) -> dict | None:
    xc, sc = f"x::{f}", f"shap::{f}"
    if xc not in sample or sc not in sample:
        return None
    n = len(sample)
    idx = np.arange(n) if n <= max_points else np.sort(np.random.default_rng(seed).choice(n, max_points, replace=False))
    x = sample[xc].iloc[idx]
    s = np.round(sample[sc].iloc[idx].to_numpy(float), 5)
    numeric = pd.api.types.is_numeric_dtype(x)
    out = {"feature": f, "group": group, "kind": "numeric" if numeric else "categorical",
           "shap": s.tolist()}
    if numeric:
        xv = x.to_numpy(float)
        ok = np.isfinite(xv) & np.isfinite(s)
        out["x"] = np.round(xv[ok], 5).tolist()
        out["shap"] = s[ok].tolist()
    else:
        out["x"] = x.astype(str).tolist()
        out["categories"] = sorted(map(str, x.unique()))
    if "ds" in sample:
        out["hour"] = pd.to_datetime(sample["ds"].iloc[idx]).dt.hour.to_numpy()[ok if numeric else slice(None)].tolist()
    return out


def model_payload(out_dir: Path, variant: str, info: dict, top: int = 20, extra: list[str] | None = None,
                  max_points: int = 2000, seed: int = 0) -> dict:
    feats = list(info["features"])
    groups = info.get("groups") or {f: feature_group(f) for f in feats}
    gain = np.asarray(info.get("gain_mean") or np.zeros(len(feats)), dtype=float)
    shap = np.asarray(info["mean_abs_shap"], dtype=float) if info.get("mean_abs_shap") else np.full(len(feats), np.nan)
    signed = np.asarray(info["mean_shap"], dtype=float) if info.get("mean_shap") else np.full(len(feats), np.nan)
    gs, ss = _share(gain), _share(np.nan_to_num(shap))
    per_fit = np.array([g["gain"] for g in info.get("gain_per_fit") or [] if len(g["gain"]) == len(feats)], dtype=float)
    gain_cv = (per_fit.std(axis=0) / np.where(per_fit.mean(axis=0) > 0, per_fit.mean(axis=0), np.nan)) \
        if len(per_fit) > 1 else np.full(len(feats), np.nan)
    order = np.argsort(-(np.nan_to_num(shap) if np.isfinite(shap).any() else gain), kind="stable")
    rows = [{"feature": feats[i], "group": groups.get(feats[i], "other"), "gain": float(gain[i]),
             "gain_share": float(gs[i]), "shap": None if not np.isfinite(shap[i]) else float(shap[i]),
             "shap_share": float(ss[i]), "shap_signed": None if not np.isfinite(signed[i]) else float(signed[i]),
             "gain_cv": None if not np.isfinite(gain_cv[i]) else float(gain_cv[i]),
             "rank": int(r + 1)} for r, i in enumerate(order)]
    group_rows = []
    for g in GROUPS:
        ix = [i for i, f in enumerate(feats) if groups.get(f, "other") == g]
        if ix:
            group_rows.append({"group": g, "n_features": len(ix), "gain_share": float(gs[ix].sum()),
                               "shap_share": float(ss[ix].sum())})
    out = {"model": variant, "base_model": info.get("model"), "use_exog": bool(info.get("use_exog")),
           "source": info.get("source"), "n_features": len(feats), "n_fits": info.get("n_fits"),
           "fit_origin": info.get("fit_origin"), "n_rows": info.get("n_rows", 0),
           "n_captured": info.get("n_captured", 0), "sample_start": info.get("sample_start"),
           "sample_end": info.get("sample_end"), "base_value": info.get("base_value"),
           "explain_sec": info.get("explain_sec"), "features": rows[:top] if top else rows,
           "all_features": [r["feature"] for r in rows], "group_shares": group_rows,
           "dependence": {}, "by_hour": None}
    sample = load_sample(out_dir, info)
    if sample is None or not len(sample):
        return out
    want = [r["feature"] for r in rows[:3]] + [f for f in (extra or []) if f in feats]
    for f in dict.fromkeys(want):
        d = _dependence(sample, f, groups.get(f, "other"), max_points, seed)
        if d:
            out["dependence"][f] = d
    hours = pd.to_datetime(sample["ds"]).dt.hour
    if hours.nunique() > 1:
        gcon = {}
        for g in GROUPS:
            cols = [f"shap::{f}" for f in feats if groups.get(f, "other") == g and f"shap::{f}" in sample]
            if cols:
                gcon[g] = sample[cols].astype(float).sum(axis=1)
        frame = pd.DataFrame(gcon).assign(hour=hours.to_numpy())
        mean = frame.groupby("hour").mean()
        mabs = frame.drop(columns="hour").abs().assign(hour=hours.to_numpy()).groupby("hour").mean()
        cnt = frame.groupby("hour").size()
        out["by_hour"] = {"hours": [int(h) for h in mean.index],
                          "n": [int(c) for c in cnt.to_numpy()],
                          "mean": {g: np.round(mean[g].to_numpy(float), 5).tolist() for g in gcon},
                          "mean_abs": {g: np.round(mabs[g].to_numpy(float), 5).tolist() for g in gcon}}
    return out


def payload(out_dir: Path, status_models: dict, top: int = 20, extra: list[str] | None = None) -> dict:
    """Response of GET /experiments/{id}/explain (see api/experiments.py)."""
    doc = read_summary(out_dir)
    stored = (doc or {}).get("models", {})
    models, missing, not_tree = [], [], []
    for name, st in status_models.items():
        base = st.get("model", name.removesuffix("+cov"))
        if base not in TREE_MODELS:
            not_tree.append({"model": name, "family": st.get("family"), "status": st.get("status")})
        elif name in stored:
            models.append(model_payload(out_dir, name, stored[name], top, extra))
        elif st.get("status") == "done":
            missing.append(name)
    for name, info in stored.items():  # artefacts for variants not in the status table
        if name not in status_models:
            models.append(model_payload(out_dir, name, info, top, extra))
    return {"available": bool(models), "version": (doc or {}).get("version"), "source": (doc or {}).get("source"),
            "created": (doc or {}).get("created"), "unit_note": UNIT_NOTE, "groups": GROUPS,
            "models": models, "missing": missing, "not_tree": not_tree, "can_compute": bool(missing)}


# --------------------------------------------------------------------------- post-hoc

def explain_posthoc(cfg_dict: dict, out_dir: Path, variants: list[str] | None = None,
                    log=lambda m: None) -> dict[str, dict]:
    """Refit each tree variant of a finished experiment once, at its last refit origin, on the
    same inputs as the backtest (no conformal CV), predict the folds that model served and write
    the artefacts (source "posthoc"). Returns {variant: {"seconds": s}}."""
    from ..core.config import settings
    from ..models import registry
    from .backtest import (ExperimentConfig, _handles_nan, build_variants, fold_history, model_config,
                           prepare_inputs, window_steps)

    cfg = ExperimentConfig.from_dict(cfg_dict)
    todo = [v for v in build_variants(cfg) if v.model in TREE_MODELS and (variants is None or v.name in variants)]
    if not todo:
        return {}
    inp = prepare_inputs(cfg, log)
    folds = inp.folds
    last_refit = max([i for i, f in enumerate(folds) if f.refit] or [0])
    n_jobs = cfg.n_jobs or settings.n_jobs
    results, timing = {}, {}
    for v in todo:
        ok, reason = registry.availability(v.model)
        if not ok:
            log(f"{v.name}: skipped ({reason})")
            continue
        t0 = time.perf_counter()
        wsteps = window_steps(cfg, v.family, v.model)
        mcfg = model_config(cfg, v, inp.spec, wsteps, n_jobs)
        handles_nan = _handles_nan(v.model)
        model = registry.create(v.model, cfg.preset, cfg.model_params.get(v.model))
        model.cfg = mcfg
        rec = Recorder(v.name, v.model, v.use_exog, cfg.seed)
        origin = folds[last_refit].origin
        hist = fold_history(inp.panel, origin, cfg, v, wsteps, handles_nan)
        model.fit(hist, inp.panel.static if v.use_exog else None, dict(mcfg, skip_intervals=True))
        rec.on_fit(model, origin)
        for f in folds[last_refit:]:
            hist = fold_history(inp.panel, f.origin, cfg, v, wsteps, handles_nan)
            fut = inp.panel.future_exog(f.origin)
            if not v.use_exog:
                fut = fut[["unique_id", "ds"]]
            model.predict(cfg.horizon, fut.copy(), (0.1, 0.5, 0.9), history=hist)
        results[v.name] = rec.finish(model)
        timing[v.name] = {"seconds": round(time.perf_counter() - t0, 2)}
        log(f"{v.name}: explained in {timing[v.name]['seconds']} s")
    write(out_dir, results, source="posthoc", merge=True)
    return timing
