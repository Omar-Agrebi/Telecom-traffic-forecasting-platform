"""Model diagnostics computed from the stored forecast points (forecasts.parquet).

Everything here works on the point-level table described in `metrics.py` (unique_id, ds, origin, model,
p10, p50, p90, y, scale, step, area_type, ...). Points with a NaN actual (outages) are excluded.

Scaled error = |y - p50| / scale, where scale is the in-sample MAE of the weekly seasonal-naive on that
fold's training data. Its mean over a group of points is a pooled MASE for that group (the leaderboard
MASE instead averages per-cell MASE, so the two can differ slightly).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .significance import dm_test

N_ACTUAL_BINS = 10
N_WORST_CELLS = 15


def _prep(points: pd.DataFrame) -> pd.DataFrame:
    pts = points[np.isfinite(points["y"].to_numpy(float))].copy()
    pts["model"] = pts["model"].astype(str)
    pts["unique_id"] = pts["unique_id"].astype(str)
    y, f = pts["y"].to_numpy(float), pts["p50"].to_numpy(float)
    scale = pts["scale"].to_numpy(float)
    pts["err"] = f - y  # positive = over-forecast
    pts["ae"] = np.abs(f - y)
    pts["se"] = np.where(scale > 0, pts["ae"] / np.where(scale > 0, scale, 1.0), np.nan)
    pts["inside"] = ((y >= pts["p10"].to_numpy(float)) & (y <= pts["p90"].to_numpy(float))).astype(float)
    pts["below"] = (y < pts["p10"].to_numpy(float)).astype(float)
    pts["above"] = (y > pts["p90"].to_numpy(float)).astype(float)
    pts["width"] = pts["p90"].to_numpy(float) - pts["p10"].to_numpy(float)
    for q, c in ((0.1, "p10"), (0.5, "p50"), (0.9, "p90")):
        d = y - pts[c].to_numpy(float)
        pts[f"pb{int(q * 100)}"] = np.maximum(q * d, (q - 1) * d)
    ds = pd.to_datetime(pts["ds"])
    pts["hour"] = ds.dt.hour.to_numpy()
    pts["weekday"] = ds.dt.day_of_week.to_numpy()
    if "step" not in pts:
        pts["step"] = pts.groupby(["model", "unique_id", "origin"], observed=True).cumcount() + 1
    return pts


def _round(v, d: int = 6):
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return v
    return round(f, d) if np.isfinite(f) else None


def model_order(points: pd.DataFrame) -> list[str]:
    """Models sorted by leaderboard MASE (mean of per-cell MASE, lowest first)."""
    pts = points if "se" in points else _prep(points)
    per_cell = pts.groupby(["model", "unique_id"], observed=True)["se"].mean().groupby("model").mean()
    return per_cell.sort_values(kind="stable").index.tolist()


def by_horizon(pts: pd.DataFrame) -> list[dict]:
    g = pts.groupby(["model", "step"], observed=True)
    df = pd.DataFrame({"mase": g["se"].mean(), "mae": g["ae"].mean(), "bias": g["err"].mean(),
                       "coverage": g["inside"].mean()}).reset_index()
    return [{"model": r.model, "step": int(r.step), "mase": _round(r.mase), "mae": _round(r.mae),
             "bias": _round(r.bias), "coverage": _round(r.coverage)} for r in df.itertuples()]


def by_calendar(pts: pd.DataFrame, key: str) -> list[dict]:
    g = pts.groupby(["model", key], observed=True)
    df = pd.DataFrame({"mase": g["se"].mean(), "mae": g["ae"].mean(), "n": g["ae"].size()}).reset_index()
    return [{"model": r.model, key: int(getattr(r, key)), "mase": _round(r.mase), "mae": _round(r.mae),
             "n": int(r.n)} for r in df.itertuples()]


def calibration(pts: pd.DataFrame) -> list[dict]:
    rows = []
    for m, g in pts.groupby("model", observed=True):
        mean_y = float(g["y"].mean())
        rows.append({
            "model": m, "coverage": _round(g["inside"].mean()), "below_p10": _round(g["below"].mean()),
            "above_p90": _round(g["above"].mean()), "below_p50": _round((g["y"] < g["p50"]).mean()),
            "pinball_p10": _round(g["pb10"].mean()), "pinball_p50": _round(g["pb50"].mean()),
            "pinball_p90": _round(g["pb90"].mean()),
            "pinball": _round(np.mean([g["pb10"].mean(), g["pb50"].mean(), g["pb90"].mean()])),
            "mean_width": _round(g["width"].mean()),
            "rel_width": _round(g["width"].mean() / mean_y) if mean_y > 0 else None,
        })
    return rows


def _unit_table(pts: pd.DataFrame, units: list[str]) -> pd.DataFrame:
    """Pooled scaled error per unit (rows) x model (columns), restricted to units every model covers."""
    t = pts.groupby(units + ["model"], observed=True)["se"].mean().unstack("model")
    return t.dropna(how="any")


def ranks(pts: pd.DataFrame, order: list[str]) -> dict:
    """Rank of each model on every (origin, cell) unit; counts per rank and mean rank."""
    t = _unit_table(pts, ["origin", "unique_id"])
    t = t[[m for m in order if m in t.columns]]
    if t.empty:
        return {"unit": "origin x cell", "n_units": 0, "rows": []}
    r = t.rank(axis=1, method="min")
    n = t.shape[1]
    rows = []
    for m in t.columns:
        counts = r[m].value_counts().reindex(range(1, n + 1), fill_value=0)
        rows.append({"model": m, "counts": [int(c) for c in counts.to_numpy()], "mean_rank": _round(r[m].mean()),
                     "first_share": _round((r[m] == 1).mean())})
    return {"unit": "origin x cell", "n_units": int(len(t)), "n_models": n, "rows": rows}


def per_origin(pts: pd.DataFrame) -> list[dict]:
    g = pts.groupby(["origin", "model"], observed=True)["se"].mean().reset_index()
    return [{"origin": pd.Timestamp(r.origin).isoformat(), "model": r.model, "mase": _round(r.se)}
            for r in g.itertuples()]


def win_rate(pts: pd.DataFrame, order: list[str], h: int) -> dict:
    """matrix[i][j] = share of (origin, cell) units where model i has a lower error than model j (ties = 0.5).

    dm_pvalue[i][j] = Diebold-Mariano p-value on the cross-cell mean absolute error per (origin, ds).
    """
    t = _unit_table(pts, ["origin", "unique_id"])
    models = [m for m in order if m in t.columns]
    a = t[models].to_numpy(float)
    k = len(models)
    mat = [[None] * k for _ in range(k)]
    if len(a):
        lt = (a[:, :, None] < a[:, None, :]).mean(axis=0)
        eq = (a[:, :, None] == a[:, None, :]).mean(axis=0)
        w = lt + 0.5 * eq
        mat = [[None if i == j else _round(w[i, j], 4) for j in range(k)] for i in range(k)]
    s = pts.groupby(["model", "origin", "ds"], observed=True)["ae"].mean().unstack("model")
    dm = [[None] * k for _ in range(k)]
    for i, mi in enumerate(models):
        for j, mj in enumerate(models):
            if j <= i or mi not in s or mj not in s:
                continue
            ok = s[[mi, mj]].dropna()
            stat, p = dm_test(ok[mi].to_numpy(), ok[mj].to_numpy(), h=h)
            dm[i][j] = dm[j][i] = _round(p, 6)
    return {"models": models, "unit": "origin x cell", "n_units": int(len(a)), "matrix": mat, "dm_pvalue": dm}


def cells(pts: pd.DataFrame, order: list[str], baseline: str) -> dict:
    t = pts.groupby(["unique_id", "model"], observed=True)["se"].mean().unstack("model")
    models = [m for m in order if m in t.columns]
    t = t[models]
    area = (pts.drop_duplicates("unique_id").set_index("unique_id")["area_type"].astype(str)
            if "area_type" in pts else pd.Series(dtype=str))
    mean_y = pts.groupby("unique_id")["y"].mean()
    per_model = {m: [_round(v, 4) for v in t[m].dropna().to_numpy()] for m in models}
    cell_ids = {m: t[m].dropna().index.tolist() for m in models}
    rows = []
    for cid, r in t.iterrows():
        rr = r.dropna()
        if rr.empty:
            continue
        best = str(rr.idxmin())
        rows.append({"cell_id": str(cid), "area_type": str(area.get(cid, "unknown")), "best_model": best,
                     "best_mase": _round(rr.min()), "median_mase": _round(rr.median()),
                     "baseline_mase": _round(r.get(baseline)) if baseline in r else None,
                     "top_model_mase": _round(r.get(models[0])) if models else None,
                     "mean_actual": _round(mean_y.get(cid))})
    rows.sort(key=lambda x: -(x["median_mase"] or 0))
    return {"per_model": per_model, "cell_ids": cell_ids, "worst": rows[:N_WORST_CELLS], "n_cells": len(rows)}


def bias(pts: pd.DataFrame, order: list[str]) -> dict:
    """Mean error per model (overall, % of mean actual) and mean error per bin of the actual value."""
    summary = []
    for m, g in pts.groupby("model", observed=True):
        sy = float(g["y"].sum())
        summary.append({"model": m, "mean_error": _round(g["err"].mean()),
                        "bias_pct": _round(g["err"].sum() / sy * 100) if sy > 0 else None,
                        "over_share": _round((g["err"] > 0).mean())})
    # bins are shared by every model: all models forecast the same (cell, ds, origin) grid
    ref = pts[pts["model"] == order[0]] if order else pts
    qs = np.unique(np.quantile(ref["y"].to_numpy(float), np.linspace(0, 1, N_ACTUAL_BINS + 1)))
    bins_out: list[dict] = []
    if len(qs) >= 2:
        idx = np.clip(np.searchsorted(qs, pts["y"].to_numpy(float), side="right") - 1, 0, len(qs) - 2)
        tmp = pts.assign(_bin=idx)
        centres = tmp.groupby("_bin")["y"].mean()
        g = tmp.groupby(["model", "_bin"], observed=True)
        df = pd.DataFrame({"err": g["err"].mean(), "n": g["err"].size()}).reset_index()
        for b in sorted(centres.index):
            row = {"bin": int(b), "lo": _round(qs[b]), "hi": _round(qs[b + 1]), "mean_actual": _round(centres[b]),
                   "mean_error": {}, "mean_error_pct": {}}
            for r in df[df["_bin"] == b].itertuples():
                row["mean_error"][r.model] = _round(r.err)
                row["mean_error_pct"][r.model] = _round(r.err / centres[b] * 100) if centres[b] > 0 else None
            bins_out.append(row)
    return {"summary": summary, "by_actual": bins_out}


def pareto_front(rows: list[dict], x: str = "runtime_sec", y: str = "mase") -> list[str]:
    """Models not dominated on (runtime, error): nothing is both faster and at least as accurate."""
    ok = [r for r in rows if r.get(x) is not None and r.get(y) is not None]
    ok.sort(key=lambda r: (r[x], r[y]))
    front, best = [], np.inf
    for r in ok:
        if r[y] < best:
            front.append(r["model"])
            best = r[y]
    return front


def runtime_table(status: dict, mase_by_model: dict[str, float]) -> list[dict]:
    rows = []
    for m, st in status.items():
        if st.get("status") != "done":
            continue
        rt = float(st.get("fit_time") or 0.0) + float(st.get("predict_time") or 0.0)
        rows.append({"model": m, "family": st.get("family"), "runtime_sec": round(rt, 4),
                     "mase": _round(mase_by_model.get(m))})
    front = set(pareto_front(rows))
    for r in rows:
        r["pareto"] = r["model"] in front
    return rows


def diagnostics(points: pd.DataFrame, status: dict, baseline: str, h: int) -> dict:
    pts = _prep(points)
    if pts.empty:
        return {"models": [], "n_points": 0}
    order = model_order(pts)
    mase_pooled = pts.groupby("model")["se"].mean().to_dict()
    # leaderboard MASE: per-cell mean scaled error, then mean across cells (same rule as metrics.evaluate)
    mase_lb = pts.groupby(["model", "unique_id"], observed=True)["se"].mean().groupby("model").mean().to_dict()
    fam = {m: (status.get(m) or {}).get("family", "?") for m in order}
    return {
        "models": [{"model": m, "family": fam[m], "mase": _round(mase_lb.get(m)),
                    "mase_pooled": _round(mase_pooled[m])} for m in order],
        "baseline": baseline,
        "n_points": int(len(pts) // max(1, len(order))),
        "by_horizon": by_horizon(pts),
        "by_hour": by_calendar(pts, "hour"),
        "by_weekday": by_calendar(pts, "weekday"),
        "calibration": calibration(pts),
        "ranks": ranks(pts, order),
        "per_origin": per_origin(pts),
        "win_rate": win_rate(pts, order, h),
        "cells": cells(pts, order, baseline),
        "bias": bias(pts, order),
        "runtime": runtime_table(status, mase_lb),
        "notes": {
            "mase": "pooled mean of |y - p50| / scale over the points of each group",
            "win_rate": "share of (origin, cell) pairs where the row model has the lower MASE than the column model",
            "bias": "mean of p50 - y; positive = over-forecast",
        },
    }
