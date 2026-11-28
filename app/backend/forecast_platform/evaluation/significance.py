"""Diebold-Mariano test (with the Harvey-Leybourne-Newbold small-sample correction)."""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats


def dm_test(e_model: np.ndarray, e_base: np.ndarray, h: int = 1, power: int = 1) -> tuple[float, float]:
    """Two-sided DM test of equal accuracy. Loss |e|^power. Returns (statistic, p-value).

    A negative statistic means the model has lower loss than the baseline.
    """
    d = np.abs(np.asarray(e_model, float)) ** power - np.abs(np.asarray(e_base, float)) ** power
    d = d[np.isfinite(d)]
    n = len(d)
    if n < 10:
        return np.nan, np.nan
    dbar = d.mean()
    dc = d - dbar
    lags = max(0, min(h - 1, n - 1))
    gamma = [np.dot(dc[k:], dc[: n - k]) / n for k in range(lags + 1)]
    var = gamma[0] + 2 * sum(gamma[1:])
    if var <= 0:
        return np.nan, np.nan
    dm = dbar / np.sqrt(var / n)
    corr = np.sqrt((n + 1 - 2 * h + h * (h - 1) / n) / n)
    stat = dm * corr
    p = 2 * stats.t.sf(abs(stat), df=n - 1)
    return float(stat), float(p)


def dm_against_baseline(points: pd.DataFrame, baseline: str, h: int) -> pd.DataFrame:
    """DM per model vs baseline on the cross-cell mean absolute error per (origin, ds)."""
    pts = points[np.isfinite(points["y"].to_numpy(float))].copy()
    pts["ae"] = (pts["y"] - pts["p50"]).abs()
    s = pts.groupby(["model", "origin", "ds"], observed=True)["ae"].mean().unstack("model")
    if baseline not in s.columns:
        return pd.DataFrame(columns=["model", "dm_stat", "dm_pvalue"])
    rows = []
    for m in s.columns:
        if m == baseline:
            continue
        ok = s[[m, baseline]].dropna()
        stat, p = dm_test(ok[m].to_numpy(), ok[baseline].to_numpy(), h=h)
        rows.append({"model": m, "dm_stat": stat, "dm_pvalue": p})
    return pd.DataFrame(rows, columns=["model", "dm_stat", "dm_pvalue"])
