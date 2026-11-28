"""Post-hoc forecast ensembles built from the stored fold forecasts (forecasts.parquet).

No model is refitted: every ensemble combines the P10/P50/P90 that the member models already produced
for each (cell, origin, ds). Variants:

- ``ens_mean_top3``   mean of the 3 best members;
- ``ens_median_top3`` median of the 3 best members;
- ``ens_all_median``  median over every non-baseline model (no selection, no weights);
- ``ens_stacked``     inverse-error weighting over every non-baseline model, w_m ~ 1 / MASE_m.

No leakage. "Best" and the weights are chosen separately for every origin, from the errors of the
members on earlier forecasts only: points with ``origin < o`` *and* ``ds < o`` (expanding window; the
second condition matters when the step is shorter than the horizon, so a previous origin's later
targets are not yet observed at ``o``). The error is the pooled MASE (mean of |y - p50| / scale) over
those points, restricted to the points every member forecast. At the first origin there is no history:
every variant falls back to equal weights over all non-baseline models (top-3 variants included).

Quantiles are combined by quantile averaging (Vincentization): the ensemble P10 is the same weighted
mean (or median) of the members' P10, and likewise for P50 and P90. With members that satisfy
P10 <= P50 <= P90, a weighted mean or an element-wise median keeps that order; the three values are
sorted afterwards as a guard against members that violate it.

The ensemble rows reuse the y, scale and segment columns of the original points, so their MASE uses
exactly the same scale as every other model.
"""
from __future__ import annotations

import time

import numpy as np
import pandas as pd

FAMILY = "ensemble"
TOP_K = 3
VARIANTS = ("ens_mean_top3", "ens_median_top3", "ens_all_median", "ens_stacked")
KEY = ["unique_id", "origin", "ds"]
Q = ("p10", "p50", "p90")

DESCRIPTION = {
    "ens_mean_top3": "mean of the P10/P50/P90 of the 3 models with the lowest MASE on earlier origins",
    "ens_median_top3": "median of the P10/P50/P90 of the 3 models with the lowest MASE on earlier origins",
    "ens_all_median": "median of the P10/P50/P90 over all non-baseline models",
    "ens_stacked": "weighted mean over all non-baseline models, weight = 1 / MASE on earlier origins",
}
NOTES = {
    "selection": "top-3 and weights are chosen per origin from errors on earlier origins only "
                 "(points with origin < o and ds < o, expanding window)",
    "first_origin": "no history at the first origin: equal weights over all non-baseline models",
    "quantiles": "P10/P50/P90 combined by the same weights (quantile averaging, Vincentization)",
    "runtime": "an ensemble needs every member forecast, so its runtime is the sum of the members' runtimes",
    "scale": "MASE uses the same per-fold seasonal-naive scale as every other model",
}


def is_ensemble(model: str) -> bool:
    return str(model).startswith("ens_")


def _members(points: pd.DataFrame, baseline: str) -> list[str]:
    ms = sorted(map(str, points["model"].astype(str).unique()))
    return [m for m in ms if m != baseline and not is_ensemble(m)]


def _wide(points: pd.DataFrame, members: list[str]) -> tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    """Unit metadata (one row per cell x origin x ds) and one unit x member table per quantile."""
    pts = points.assign(model=points["model"].astype(str), unique_id=points["unique_id"].astype(str))
    sub = pts[pts["model"].isin(members)]
    w = sub.set_index(KEY + ["model"])[list(Q)].unstack("model")
    wide = {q: w[q].reindex(columns=members) for q in Q}
    idx = wide["p50"].index
    meta = pts.drop_duplicates(KEY).set_index(KEY).drop(columns=["model", *Q]).reindex(idx)
    # y / scale: first finite value over all models (identical across models by construction)
    for c in ("y", "scale"):
        if c in pts:
            meta[c] = pts.groupby(KEY, observed=True)[c].first().reindex(idx)
    return meta, wide


def scaled_errors(meta: pd.DataFrame, p50: pd.DataFrame) -> pd.DataFrame:
    """|y - p50| / scale per unit x member; NaN where y is missing or scale <= 0."""
    y = meta["y"].to_numpy(float)[:, None]
    s = meta["scale"].to_numpy(float)[:, None]
    with np.errstate(invalid="ignore", divide="ignore"):
        e = np.abs(p50.to_numpy(float) - y) / np.where(s > 0, s, np.nan)
    return pd.DataFrame(e, index=p50.index, columns=p50.columns)


def plan(meta: pd.DataFrame, p50: pd.DataFrame, top_k: int = TOP_K) -> list[dict]:
    """Per origin: history size, member scores, top-k and inverse-error weights.

    Uses only points observed before the origin (origin < o and ds < o).
    """
    err = scaled_errors(meta, p50)
    origins_u = pd.to_datetime(meta.index.get_level_values("origin"))
    ds_u = pd.to_datetime(meta.index.get_level_values("ds"))
    members = list(p50.columns)
    out = []
    for o in sorted(origins_u.unique()):
        o = pd.Timestamp(o)
        at_o = (origins_u == o)
        cand = [m for m in members if np.isfinite(p50.loc[at_o, m].to_numpy(float)).any()]
        hist = err[(origins_u < o) & (ds_u < o)][cand]
        common = hist.dropna(how="any")
        scores = (common if len(common) else hist).mean()
        scores = scores[np.isfinite(scores.to_numpy(float))]
        fallback = scores.empty
        if fallback:
            top = list(cand)
            weights = {m: 1.0 / len(cand) for m in cand} if cand else {}
        else:
            ranked = scores.sort_values(kind="stable")
            top = [str(m) for m in ranked.index[:top_k]]
            inv = 1.0 / ranked.clip(lower=1e-9)
            weights = {str(m): float(v) for m, v in (inv / inv.sum()).items()}
        out.append({"origin": o, "n_history_points": int(len(common) if len(common) else len(hist.dropna(how="all"))),
                    "fallback": bool(fallback), "candidates": cand,
                    "scores": {str(m): float(v) for m, v in scores.items()}, "top": top, "weights": weights})
    return out


def _wmean(a: np.ndarray, w: np.ndarray) -> np.ndarray:
    ok = np.isfinite(a)
    num = np.where(ok, a, 0.0) @ w
    den = ok.astype(float) @ w
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(den > 0, num / den, np.nan)


def _nanmedian(a: np.ndarray) -> np.ndarray:
    out = np.full(a.shape[0], np.nan)
    ok = np.isfinite(a).any(axis=1)
    if ok.any():
        out[ok] = np.nanmedian(a[ok], axis=1)
    return out


def combine(meta: pd.DataFrame, wide: dict[str, pd.DataFrame], plans: list[dict]) -> pd.DataFrame:
    """Ensemble point rows (same columns as the input points) for every variant."""
    members = list(wide["p50"].columns)
    origins_u = pd.to_datetime(meta.index.get_level_values("origin"))
    arrs = {q: wide[q].to_numpy(float) for q in Q}
    res = {v: {q: np.full(len(meta), np.nan) for q in Q} for v in VARIANTS}
    for pl in plans:
        rows = np.flatnonzero(origins_u == pl["origin"])
        if not len(rows):
            continue
        col = {m: i for i, m in enumerate(members)}
        top = [col[m] for m in pl["top"]]
        cand = [col[m] for m in pl["candidates"]]
        w_all = np.zeros(len(members))
        for m, w in pl["weights"].items():
            w_all[col[m]] = w
        w_top = np.zeros(len(members))
        w_top[top] = 1.0
        for q in Q:
            a = arrs[q][rows]
            res["ens_mean_top3"][q][rows] = _wmean(a, w_top)
            res["ens_median_top3"][q][rows] = _nanmedian(a[:, top])
            res["ens_all_median"][q][rows] = _nanmedian(a[:, cand])
            res["ens_stacked"][q][rows] = _wmean(a, w_all)
    base = meta.reset_index()
    frames = []
    for v in VARIANTS:
        stack = np.column_stack([res[v][q] for q in Q])
        fin = np.isfinite(stack).all(axis=1)
        stack[fin] = np.sort(stack[fin], axis=1)  # guard: keep P10 <= P50 <= P90
        f = base.copy()
        for i, q in enumerate(Q):
            f[q] = stack[:, i]
        f["model"] = v
        frames.append(f)
    return pd.concat(frames, ignore_index=True)


def build_ensembles(points: pd.DataFrame, baseline: str, top_k: int = TOP_K) -> tuple[pd.DataFrame, dict]:
    """Ensemble points (same schema as `points`) and a JSON-friendly description of the selection."""
    t0 = time.perf_counter()
    members = _members(points, baseline)
    if len(members) < 2:
        return points.iloc[0:0].copy(), {"available": False, "reason": "needs at least 2 non-baseline models",
                                          "members": members}
    meta, wide = _wide(points, members)
    plans = plan(meta, wide["p50"], top_k)
    ens = combine(meta, wide, plans)
    cols = [c for c in points.columns if c in ens.columns]
    ens = ens[cols]
    info = {
        "available": True, "variants": list(VARIANTS), "description": DESCRIPTION, "notes": NOTES,
        "members": members, "top_k": top_k, "compute_sec": round(time.perf_counter() - t0, 4),
        "per_origin": [{"origin": p["origin"].isoformat(), "fallback": p["fallback"],
                        "n_history_points": p["n_history_points"], "top": p["top"],
                        "weights": {m: round(w, 4) for m, w in p["weights"].items()}} for p in plans],
    }
    return ens, info


def ensemble_status(status: dict, info: dict) -> dict:
    """Status entries (same shape as the experiment's per-variant status) for the ensemble rows."""
    if not info.get("available"):
        return {}
    mem = [status.get(m) or {} for m in info["members"]]
    fit = float(sum(float(s.get("fit_time") or 0.0) for s in mem))
    pred = float(sum(float(s.get("predict_time") or 0.0) for s in mem)) + float(info.get("compute_sec", 0.0))
    return {v: {"model": v, "family": FAMILY, "use_exog": False, "status": "done", "error": None,
                "fit_time": fit, "predict_time": pred, "n_fits": 0,
                "train_window": "post-hoc, from stored forecasts"} for v in VARIANTS}


def with_ensembles(points: pd.DataFrame, status: dict, baseline: str) -> tuple[pd.DataFrame, dict, dict]:
    """Points and status extended with the ensemble variants, plus the selection info."""
    ens, info = build_ensembles(points, baseline)
    if not info.get("available"):
        return points, status, info
    pts = points.assign(model=points["model"].astype(str))
    allp = pd.concat([pts, ens.assign(model=ens["model"].astype(str))], ignore_index=True)
    for c in points.columns:  # keep categorical segment columns categorical
        if isinstance(points[c].dtype, pd.CategoricalDtype) and c != "model":
            allp[c] = allp[c].astype("category")
    return allp, {**status, **ensemble_status(status, info)}, info
