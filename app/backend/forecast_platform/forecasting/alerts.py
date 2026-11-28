"""Capacity alerts from quantile forecasts of cell load.

load = traffic_mb x 8 / (capacity_mbps x seconds per step)
An alert is raised when the P90 load exceeds the threshold (default 80%).
The probability of exceeding the threshold is interpolated from the quantiles with a split-normal
distribution: median P50, lower scale (P50-P10)/1.2816, upper scale (P90-P50)/1.2816, which
reproduces the three quantiles exactly.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.stats import norm

Z90 = norm.ppf(0.9)


def prob_exceed(p10, p50, p90, thr) -> np.ndarray:
    p10, p50, p90 = (np.asarray(x, float) for x in (p10, p50, p90))
    thr = np.broadcast_to(np.asarray(thr, float), p50.shape)
    s_hi = np.maximum((p90 - p50) / Z90, 1e-12)
    s_lo = np.maximum((p50 - p10) / Z90, 1e-12)
    above = 1 - norm.cdf((thr - p50) / s_hi)          # thr >= median
    below = 1 - norm.cdf((thr - p50) / s_lo)          # thr < median
    return np.where(thr >= p50, above, below)


def to_load(fc: pd.DataFrame, capacity: pd.Series, step_seconds: int, target: str) -> pd.DataFrame:
    """Add load_p10/p50/p90 columns. capacity: unique_id -> capacity_mbps."""
    out = fc.copy()
    if target == "load_pct":
        for q in ("p10", "p50", "p90"):
            out[f"load_{q}"] = out[q]
        return out
    cap = out["unique_id"].map(capacity.astype(float)).to_numpy()
    for q in ("p10", "p50", "p90"):
        out[f"load_{q}"] = out[q].to_numpy() * 8.0 / (cap * step_seconds)
    return out


def compute_alerts(fc: pd.DataFrame, threshold: float = 0.8, static: pd.DataFrame | None = None) -> pd.DataFrame:
    """One row per cell: alert flag, first crossing of P90 over threshold, peak loads, probability."""
    f = fc.copy()
    f["prob_exceed"] = prob_exceed(f["load_p10"], f["load_p50"], f["load_p90"], threshold)
    rows = []
    for uid, g in f.groupby("unique_id", sort=True):
        g = g.sort_values("ds")
        over = g[g["load_p90"] > threshold]
        ipk = g["load_p90"].idxmax()
        rows.append({
            "cell_id": uid,
            "alert": len(over) > 0,
            "first_crossing": str(over["ds"].iloc[0]) if len(over) else None,
            "hours_over": int(len(over)),
            "peak_time": str(g.loc[ipk, "ds"]),
            "peak_load_p50": float(g["load_p50"].max()),
            "peak_load_p90": float(g.loc[ipk, "load_p90"]),
            "prob_exceed": float(g["prob_exceed"].max()),
        })
    out = pd.DataFrame(rows)
    if static is not None:
        s = static.rename(columns={"unique_id": "cell_id"})
        keep = [c for c in ("cell_id", "area_type", "band", "capacity_mbps", "lat", "lon") if c in s.columns]
        out = out.merge(s[keep].assign(cell_id=lambda d: d.cell_id.astype(str)), on="cell_id", how="left")
    return out.sort_values(["alert", "prob_exceed", "peak_load_p90"], ascending=False).reset_index(drop=True), f
