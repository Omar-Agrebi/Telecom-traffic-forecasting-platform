"""Forecast metrics. Points with a NaN actual (outages) are always excluded.

Point-level table columns: unique_id, ds, origin, model, p10, p50, p90, y, scale
(scale = in-sample MAE of the weekly seasonal-naive on that fold's training data).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

QUANTILES = (0.1, 0.5, 0.9)


def mae(y, f) -> float:
    y, f = _clean(y, f)
    return float(np.mean(np.abs(y - f))) if len(y) else np.nan


def rmse(y, f) -> float:
    y, f = _clean(y, f)
    return float(np.sqrt(np.mean((y - f) ** 2))) if len(y) else np.nan


def wape(y, f) -> float:
    y, f = _clean(y, f)
    den = np.sum(np.abs(y))
    return float(np.sum(np.abs(y - f)) / den) if den > 0 else np.nan


def smape(y, f) -> float:
    """Mean of 2|e| / (|y| + |f|), skipping points where both are 0. Range 0..2."""
    y, f = _clean(y, f)
    den = np.abs(y) + np.abs(f)
    m = den > 0
    return float(np.mean(2 * np.abs(y - f)[m] / den[m])) if m.any() else np.nan


def mase(y, f, scale) -> float:
    y, f, s = _clean(y, f, scale)
    m = s > 0
    return float(np.mean(np.abs(y - f)[m] / s[m])) if m.any() else np.nan


def pinball(y, q, tau: float) -> float:
    y, q = _clean(y, q)
    d = y - q
    return float(np.mean(np.maximum(tau * d, (tau - 1) * d))) if len(y) else np.nan


def mean_pinball(y, p10, p50, p90) -> float:
    return float(np.nanmean([pinball(y, p10, 0.1), pinball(y, p50, 0.5), pinball(y, p90, 0.9)]))


def coverage(y, lo, hi) -> float:
    y, lo, hi = _clean(y, lo, hi)
    return float(np.mean((y >= lo) & (y <= hi))) if len(y) else np.nan


def _clean(*arrs):
    a = [np.asarray(x, dtype=float) for x in arrs]
    m = np.ones(len(a[0]), dtype=bool)
    for x in a:
        m &= np.isfinite(x)
    return [x[m] for x in a]


METRIC_NAMES = ["mase", "mae", "rmse", "wape", "smape", "pinball", "coverage", "skill"]
LOWER_IS_BETTER = {"mase": True, "mae": True, "rmse": True, "wape": True, "smape": True, "pinball": True,
                   "coverage": None, "skill": False, "mase_median": True, "mean_rank": True}


def point_metrics(df: pd.DataFrame) -> dict:
    """All metrics over one set of points (one model)."""
    y, f = df["y"].to_numpy(float), df["p50"].to_numpy(float)
    return {
        "mae": mae(y, f), "rmse": rmse(y, f), "wape": wape(y, f), "smape": smape(y, f),
        "mase": mase(y, f, df["scale"].to_numpy(float)),
        "pinball": mean_pinball(y, df["p10"], df["p50"], df["p90"]),
        "coverage": coverage(y, df["p10"], df["p90"]),
        "n_points": int(np.isfinite(y).sum()),
    }


def evaluate(points: pd.DataFrame, baseline: str = "seasonal_naive") -> pd.DataFrame:
    """Leaderboard over a set of points: one row per model.

    - MAE, RMSE, WAPE, sMAPE, pinball, coverage pooled over all points;
    - MASE: per-cell MASE, then mean and median across cells; mean rank of the model across cells;
    - skill = 1 - MAE(model) / MAE(baseline) on the points both models forecast.
    """
    pts = points[np.isfinite(points["y"].to_numpy(float))]
    if pts.empty:
        return pd.DataFrame(columns=["model"])
    rows = []
    per_cell = (pts.assign(_ae=(pts["y"] - pts["p50"]).abs() / pts["scale"].where(pts["scale"] > 0))
                .groupby(["model", "unique_id"], observed=True)["_ae"].mean().unstack("model"))
    ranks = per_cell.rank(axis=1, method="average").mean(axis=0)
    base = pts[pts["model"] == baseline].set_index(["unique_id", "ds", "origin"])["p50"]
    for model, g in pts.groupby("model", observed=True, sort=False):
        r = {"model": model, **point_metrics(g)}
        r["mase"] = float(per_cell[model].mean())
        r["mase_median"] = float(per_cell[model].median())
        r["mean_rank"] = float(ranks.get(model, np.nan))
        if len(base):
            gi = g.set_index(["unique_id", "ds", "origin"])
            common = gi.index.intersection(base.index)
            if len(common):
                yy = gi.loc[common, "y"].to_numpy(float)
                mae_m = mae(yy, gi.loc[common, "p50"].to_numpy(float))
                mae_b = mae(yy, base.loc[common].to_numpy(float))
                r["skill"] = 1 - mae_m / mae_b if mae_b > 0 else np.nan
            else:
                r["skill"] = np.nan
        rows.append(r)
    out = pd.DataFrame(rows)
    return out.sort_values("mase").reset_index(drop=True)


def per_cell_metrics(points: pd.DataFrame) -> pd.DataFrame:
    pts = points[np.isfinite(points["y"].to_numpy(float))]
    rows = []
    for (model, uid), g in pts.groupby(["model", "unique_id"], observed=True):
        rows.append({"model": model, "unique_id": uid, **point_metrics(g)})
    return pd.DataFrame(rows)
