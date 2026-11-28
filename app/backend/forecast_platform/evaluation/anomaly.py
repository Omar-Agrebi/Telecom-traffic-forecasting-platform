"""Anomaly-detection lab: detectors on the hourly cell series, scored against the generator's ground truth.

All detectors work on L = log1p(traffic_mb) as a (cells x hours) matrix and return an upward score
(higher = more anomalous). Everything is vectorised numpy/pandas.

  seasonal_z   expected = median of the same hour-of-week over the previous 6 weeks that were in the same calendar
               regime (same `period`, not a holiday/Eid), at least 2 of them (causal; blind for ~2 weeks after a regime change)
  stl_like     expected = centred 7-day rolling-median trend + median hour-of-week profile per period (non-causal)
  naive_ratio  expected = same hour one week ago (the seasonal-naive forecast)
  iforest      IsolationForest on the three residuals + hour/weekday (unsupervised, symmetric: also flags drops)

Residuals are scaled by a robust per-(cell, hour-of-day) MAD, so scores are comparable "robust z" values.
Evaluation is at event level on hourly windows (see `evaluate`). Ground truth is never used to fit a
detector; it is only used to pick the operating threshold on the first half of the period, and the headline
numbers are reported on the second half.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import warnings

import numpy as np
import pandas as pd

WEEK = 168
LOOKBACK_WEEKS = 6
WARMUP = 4 * WEEK  # no score before 4 weeks of history (baseline lags need history)
DETECTORS = {
    "seasonal_z": "Robust seasonal z-score",
    "stl_like": "STL-like residual",
    "naive_ratio": "Seasonal-naive ratio",
    "iforest": "Isolation Forest",
    "per_device_z": "Volume-per-device z-score",
    "combined": "Combined (max of per-device z and seasonal z)",
}
PER_DEVICE_EPS = 1.0  # MB, floors log() on empty / near-empty slots (0.01 was 4x worse on the first half: single-slot noise)
N_THR = 40


@dataclass
class Context:
    cells: list[str]
    times: pd.DatetimeIndex
    L: np.ndarray                      # (C, T) log1p traffic, NaN where missing
    special: np.ndarray                # (C, T) bool: holiday / eid
    period: np.ndarray                 # (C, T) int8 period code
    expected: dict[str, np.ndarray]    # detector -> (C, T) expected log value
    scale: dict[str, np.ndarray]       # detector -> (C, T) residual scale (log units)
    score: dict[str, np.ndarray]       # detector -> (C, T) upward score, NaN in warm-up / missing
    thr_grid: dict[str, np.ndarray] = field(default_factory=dict)
    gt: dict = field(default_factory=dict)  # masks and windows (see build_truth)


# --------------------------------------------------------------------------- matrices

def to_matrix(df: pd.DataFrame, target: str):
    ts = pd.DatetimeIndex(np.sort(df["timestamp"].unique()))
    cells = sorted(df["cell_id"].astype(str).unique())
    ci = pd.Categorical(df["cell_id"].astype(str), categories=cells).codes
    ti = ts.get_indexer(pd.DatetimeIndex(df["timestamp"]))
    y = np.full((len(cells), len(ts)), np.nan)
    y[ci, ti] = df[target].to_numpy(float)
    sp = np.zeros_like(y, dtype=bool)
    if "special_day" in df:
        sp[ci, ti] = (df["special_day"].astype(str) != "none").to_numpy()
    per = np.zeros(y.shape, dtype=np.int8)
    if "period" in df:
        per[ci, ti] = pd.Categorical(df["period"].astype(str)).codes
    return cells, ts, y, sp, per


def _lag(a: np.ndarray, k: int) -> np.ndarray:
    out = np.full_like(a, np.nan)
    if k < a.shape[1]:
        out[:, k:] = a[:, :-k]
    return out


def _how_median(a: np.ndarray, how: np.ndarray) -> np.ndarray:
    """Median over time of `a` per (cell, hour-of-week) -> (C, T) broadcast."""
    out = np.full_like(a, np.nan)
    for h in range(WEEK):
        idx = np.where(how == h)[0]
        if len(idx):
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                m = np.nanmedian(a[:, idx], axis=1)
            out[:, idx] = m[:, None]
    return out


def _scale(resid: np.ndarray, hod: np.ndarray) -> np.ndarray:
    """1.4826 * MAD of the residual per (cell, hour-of-day), floored to avoid division by ~0."""
    out = np.full_like(resid, np.nan)
    for h in range(24):
        idx = np.where(hod == h)[0]
        r = resid[:, idx]
        med = np.nanmedian(r, axis=1)
        mad = np.nanmedian(np.abs(r - med[:, None]), axis=1) * 1.4826
        out[:, idx] = mad[:, None]
    floor = max(0.02, float(np.nanmedian(out)) * 0.25) if np.isfinite(out).any() else 0.02
    return np.maximum(out, floor)


# --------------------------------------------------------------------------- detectors

def expected_seasonal(L: np.ndarray, special: np.ndarray, period: np.ndarray, week: int = WEEK) -> np.ndarray:
    lags = []
    for k in range(1, LOOKBACK_WEEKS + 1):
        lag = _lag(L, k * week)
        same = (_lag(period.astype(float), k * week) == period) & ~_lag(special.astype(float), k * week).astype(bool)
        lags.append(np.where(same, lag, np.nan))
    stack = np.stack(lags)
    ok = np.isfinite(stack).sum(0) >= 2
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        m = np.nanmedian(stack, axis=0)
    m[~ok] = np.nan
    return m


def expected_stl(L: np.ndarray, how: np.ndarray, special: np.ndarray, period: np.ndarray) -> np.ndarray:
    trend = (pd.DataFrame(L.T).rolling(WEEK + 1, center=True, min_periods=WEEK // 2).median().to_numpy().T)
    d = np.where(special, np.nan, L - trend)
    seas = np.full_like(L, np.nan)
    for p in np.unique(period):
        sel = period == p
        part = _how_median(np.where(sel, d, np.nan), how)
        seas[sel] = part[sel]
    return trend + seas


def per_device_score(fine: pd.DataFrame, target: str, times: pd.DatetimeIndex, cells: list[str]) -> np.ndarray | None:
    """Volume-per-device robust z at the base resolution, aggregated to the hourly grid (C, T).

    r = log((traffic + eps) / (active_devices + 1)); expected = median of the same slot-of-week over up to 6 previous
    weeks in the same calendar regime; scale = MAD per (cell, hour-of-day). Aggregation to hours: z is averaged over a
    trailing 1-hour window (4 slots, so a 1-2 h surge is not split across hour boundaries) and each hour takes the max
    of the window means ending inside it. A plain max over quarter-hours is dominated by single-slot noise; a 2-slot
    mean was in between. Variants were compared on the FIRST half only (rank of the injected anomalies among normal
    hours), never on the second half.
    """
    f_cells, f_ts, y, sp, per = to_matrix(fine, target)
    _, _, d, _, _ = to_matrix(fine, "active_devices")
    if f_cells != cells:
        return None
    step = (f_ts[1] - f_ts[0]) if len(f_ts) > 1 else pd.Timedelta(hours=1)
    sph = max(1, int(round(pd.Timedelta(hours=1) / step)))
    T = len(times)
    if len(f_ts) != T * sph or f_ts[0] != times[0]:
        return None
    r = np.log((np.maximum(y, 0) + PER_DEVICE_EPS) / (np.nan_to_num(d, nan=0.0) + 1.0))
    r[~np.isfinite(y)] = np.nan
    week = WEEK * sph
    r_exp = expected_seasonal(r, sp, per, week)
    res = r - r_exp
    res[:, :WARMUP * sph] = np.nan
    hod = f_ts.hour.to_numpy()
    z = res / _scale(res, hod)
    if sph > 1:
        z = pd.DataFrame(z.T).rolling(sph, min_periods=max(1, sph // 2)).mean().to_numpy().T
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            z = np.nanmax(z.reshape(z.shape[0], T, sph), axis=2)
    return z


def build_context(df: pd.DataFrame, target: str, truth: dict | None = None, iforest: bool = True, seed: int = 42,
                  fine: pd.DataFrame | None = None) -> Context:
    cells, ts, y, special, period = to_matrix(df, target)
    L = np.log1p(np.where(np.isfinite(y), np.maximum(y, 0), np.nan))
    how = (ts.day_of_week.to_numpy() * 24 + ts.hour.to_numpy())
    hod = ts.hour.to_numpy()
    exp = {"seasonal_z": expected_seasonal(L, special, period), "stl_like": expected_stl(L, how, special, period), "naive_ratio": _lag(L, WEEK)}
    scale, score = {}, {}
    for k, e in exp.items():
        r = L - e
        r[:, :WARMUP] = np.nan
        scale[k] = _scale(r, hod)
        score[k] = r / scale[k]
    zs = {k: score[k].copy() for k in list(score)}  # the signed z is the upward score
    if iforest:
        exp["iforest"], scale["iforest"] = exp["seasonal_z"], scale["seasonal_z"]
        score["iforest"] = _iforest_score(zs, how, ts, seed)
    if fine is not None and "active_devices" in fine:
        pd_z = per_device_score(fine, target, ts, cells)
        if pd_z is not None:
            exp["per_device_z"], scale["per_device_z"] = exp["seasonal_z"], scale["seasonal_z"]  # band display falls back to seasonal_z
            score["per_device_z"] = pd_z
            exp["combined"], scale["combined"] = exp["seasonal_z"], scale["seasonal_z"]
            score["combined"] = np.fmax(pd_z, zs["seasonal_z"])
    ctx = Context(cells, ts, L, special, period, exp, scale, score)
    for k, s in score.items():
        v = s[np.isfinite(s)]
        if k == "iforest":
            lo, hi = np.quantile(v, 0.97), np.quantile(v, 0.99999)
            ctx.thr_grid[k] = np.round(np.linspace(lo, hi, N_THR), 4)
        else:
            ctx.thr_grid[k] = np.round(np.linspace(1.5, 12.0, N_THR), 3)
    ctx.gt = build_truth(ctx, truth or {})
    return ctx


def _iforest_score(zs: dict, how: np.ndarray, ts: pd.DatetimeIndex, seed: int) -> np.ndarray:
    from sklearn.ensemble import IsolationForest
    C, T = zs["seasonal_z"].shape
    clip = lambda a: np.clip(a, -15, 15)  # noqa: E731
    hour = np.broadcast_to(ts.hour.to_numpy()[None, :], (C, T))
    dow = np.broadcast_to(ts.day_of_week.to_numpy()[None, :], (C, T))
    X = np.stack([clip(zs["seasonal_z"]), clip(zs["stl_like"]), clip(zs["naive_ratio"]), hour, dow], -1).reshape(-1, 5)
    ok = np.isfinite(X).all(1)
    rng = np.random.default_rng(seed)
    idx = np.where(ok)[0]
    fit_idx = rng.choice(idx, size=min(150_000, len(idx)), replace=False)
    m = IsolationForest(n_estimators=100, max_samples=512, contamination="auto", random_state=seed, n_jobs=-1)
    m.fit(X[fit_idx])
    out = np.full(C * T, np.nan)
    out[ok] = -m.score_samples(X[ok])
    return out.reshape(C, T)


# --------------------------------------------------------------------------- ground truth

def _windows(df: pd.DataFrame | None, cells: list[str], ts: pd.DatetimeIndex, pad: int = 0) -> list[tuple[int, int, int]]:
    """(cell_idx, first_hour_idx, last_hour_idx) per window, clipped to the grid."""
    if df is None or not len(df):
        return []
    cmap = {c: i for i, c in enumerate(cells)}
    t0 = ts[0]
    out = []
    for r in df.itertuples():
        if r.cell_id not in cmap:
            continue
        a = int((r.start.floor("h") - t0) / pd.Timedelta(hours=1)) - pad
        b = int((np.ceil((r.end - t0) / pd.Timedelta(hours=1)))) - 1 + pad
        a, b = max(a, 0), min(b, len(ts) - 1)
        if b >= a:
            out.append((cmap[r.cell_id], a, b))
    return out


def _mask(wins: list[tuple[int, int, int]], shape: tuple[int, int]) -> np.ndarray:
    m = np.zeros(shape, dtype=bool)
    for c, a, b in wins:
        m[c, a:b + 1] = True
    return m


def build_truth(ctx: Context, truth: dict) -> dict:
    shape = ctx.L.shape
    an = _windows(truth.get("anomalies"), ctx.cells, ctx.times)
    ou = _windows(truth.get("outages"), ctx.cells, ctx.times)
    ev = _windows(truth.get("events"), ctx.cells, ctx.times, pad=1)
    sp = ctx.special | _lag(ctx.special.astype(float), WEEK).astype(bool)   # a holiday, and the same hour a week later
    chg = np.zeros(shape, dtype=bool)                                       # 7 days after a period change (baseline from the old regime)
    ch = np.zeros(shape, dtype=bool)
    ch[:, 1:] = ctx.period[:, 1:] != ctx.period[:, :-1]
    for c, i in zip(*np.nonzero(ch)):
        chg[c, max(0, i - 24):i + WEEK] = True
    return {"anomalies": an, "outages": ou, "events": ev, "an_mask": _mask(an, shape), "ou_mask": _mask(ou, shape),
            "ev_mask": _mask(ev, shape) | sp | chg}


# --------------------------------------------------------------------------- evaluation

def _fill_gaps(m: np.ndarray) -> np.ndarray:
    """Close one-hour gaps so a spike split by a single quiet hour is one alert."""
    g = np.zeros_like(m)
    g[:, 1:-1] = m[:, :-2] & m[:, 2:]
    return m | g


def runs(mask: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Runs of True along axis 1 -> (cell_idx, first, last) arrays."""
    C, T = mask.shape
    p = np.zeros((C, T + 2), dtype=np.int8)
    p[:, 1:-1] = mask
    d = np.diff(p, axis=1)
    sc, si = np.nonzero(d == 1)
    ec, ei = np.nonzero(d == -1)
    return sc, si, ei - 1  # starts and ends are in the same (row-major) order


def _any_in(cs: np.ndarray, c: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """cs = cumsum of a bool matrix padded with a leading zero column. True where any in [a, b]."""
    return (cs[c, b + 1] - cs[c, a]) > 0


def _cs(m: np.ndarray) -> np.ndarray:
    return np.concatenate([np.zeros((m.shape[0], 1), dtype=np.int32), np.cumsum(m, axis=1, dtype=np.int32)], axis=1)


def classify(ctx: Context, det: str, thr: float, lo: int, hi: int) -> dict:
    """Alerts of one detector at one threshold within hour range [lo, hi): runs and their label."""
    s = ctx.score[det]
    m = np.zeros(s.shape, dtype=bool)
    m[:, lo:hi] = np.nan_to_num(s[:, lo:hi], nan=-np.inf) > thr
    m = _fill_gaps(m)
    c, a, b = runs(m)
    g = ctx.gt
    tp = _any_in(_cs(g["an_mask"]), c, a, b) if len(c) else np.zeros(0, bool)
    ex = _any_in(_cs(g["ev_mask"]), c, a, b) if len(c) else np.zeros(0, bool)
    label = np.where(tp, "TP", np.where(ex, "explained", "FP"))
    return {"mask": m, "c": c, "a": a, "b": b, "label": label}


def evaluate(ctx: Context, det: str, thr: float, lo: int, hi: int, delay: bool = False) -> dict:
    """Event-level precision / recall / F1 on hour range [lo, hi).

    precision        = TP / (TP + FP): alerts on a known event or holiday are 'explained' and left out (a calendar filter
                       would suppress them); `precision_strict` counts them as false positives.
    recall           = ground-truth anomalies starting in the range with at least one alert hour inside their window.
    """
    r = classify(ctx, det, thr, lo, hi)
    lab = r["label"]
    tp, fp, ex = int((lab == "TP").sum()), int((lab == "FP").sum()), int((lab == "explained").sum())
    wins = [(c, a, b) for c, a, b in ctx.gt["anomalies"] if lo <= a < hi]
    cs = _cs(r["mask"])
    hit, delays = 0, []
    for c, a, b in wins:
        if cs[c, b + 1] - cs[c, a] > 0:
            hit += 1
            if delay:
                first = int(np.argmax(r["mask"][c, a:b + 1]))
                delays.append(first)
    n_gt = len(wins)
    prec = tp / (tp + fp) if tp + fp else None
    prec_strict = tp / (tp + fp + ex) if tp + fp + ex else None
    rec = hit / n_gt if n_gt else None
    f1 = 2 * prec * rec / (prec + rec) if prec and rec else (0.0 if prec is not None and rec is not None else None)
    days = max(1.0, (hi - lo) / 24)
    out = {"threshold": float(thr), "n_alerts": len(lab), "tp": tp, "fp": fp, "explained": ex, "n_truth": n_gt, "hit": hit,
           "precision": prec, "precision_strict": prec_strict, "recall": rec, "f1": f1,
           "alerts_per_day": len(lab) / days, "alerts_per_day_unexplained": (tp + fp) / days}
    if delay:
        out["mean_delay_h"] = float(np.mean(delays)) if delays else None
    return out


def sweep(ctx: Context, det: str, lo: int, hi: int) -> list[dict]:
    return [evaluate(ctx, det, float(t), lo, hi) for t in ctx.thr_grid[det]]


def pick_threshold(rows: list[dict]) -> float:
    """Threshold with the best F1 (ties: the higher threshold = fewer alerts)."""
    best, bt = -1.0, rows[-1]["threshold"]
    for r in rows:
        f = r["f1"] or 0.0
        if f >= best:
            best, bt = f, r["threshold"]
    return bt


def split_hours(ctx: Context) -> tuple[int, int, int]:
    """(first scored hour, midpoint of the scored period, end)."""
    T = ctx.L.shape[1]
    return WARMUP, WARMUP + (T - WARMUP) // 2, T


def summary(ctx: Context) -> dict:
    """Per detector: threshold picked on the first half, metrics on the second half, plus sweeps on both halves."""
    w, mid, T = split_hours(ctx)
    out = {}
    for det in DETECTORS:
        if det not in ctx.score:
            continue
        tr, te = sweep(ctx, det, w, mid), sweep(ctx, det, mid, T)
        thr = pick_threshold(tr)
        out[det] = {"label": DETECTORS[det], "threshold": thr, "sweep_train": tr, "sweep_test": te,
                    "train": evaluate(ctx, det, thr, w, mid, delay=True), "test": evaluate(ctx, det, thr, mid, T, delay=True),
                    "full": evaluate(ctx, det, thr, w, T, delay=True)}
    return {"detectors": out, "train_range": [str(ctx.times[w]), str(ctx.times[mid - 1])],
            "test_range": [str(ctx.times[mid]), str(ctx.times[T - 1])]}


# --------------------------------------------------------------------------- outages

def outage_eval(ctx: Context, thr: float = 2.0) -> dict:
    """Outage detection: (1) missing data in cell_view, (2) a level drop below the seasonal expectation (z < -thr)."""
    g = ctx.gt
    wins = g["outages"]
    miss = ~np.isfinite(ctx.L)
    z = ctx.score["seasonal_z"]
    drop = np.nan_to_num(z, nan=0.0) < -thr
    res = {"n_truth": len(wins), "total_outage_hours": int(g["ou_mask"].sum())}
    for name, m in (("missing_data", miss), ("level_drop", drop & ~miss)):
        cs = _cs(m)
        hit = sum(1 for c, a, b in wins if cs[c, b + 1] - cs[c, a] > 0)
        rc, ra, rb = runs(m)
        tp = int(_any_in(_cs(g["ou_mask"]), rc, ra, rb).sum()) if len(rc) else 0
        res[name] = {"hit": hit, "recall": hit / len(wins) if wins else None, "n_alerts": int(len(rc)),
                     "precision": tp / len(rc) if len(rc) else None,
                     "hours_covered": float((m & g["ou_mask"]).sum() / max(1, g["ou_mask"].sum()))}
    res["note"] = ("missing_data reads NaN slots straight from cell_view, so its recall measures that outages are visible as gaps; "
                   "level_drop looks only at observed hours (partially affected hours that were not set to NaN).")
    return res


# --------------------------------------------------------------------------- detail

def band(ctx: Context, det: str, k: float) -> tuple[np.ndarray, np.ndarray]:
    """Expected value and the +/- k-scale band in traffic units for one detector."""
    e, s = ctx.expected[det], ctx.scale[det]
    return np.expm1(e), np.expm1(e + k * s)


def detections(ctx: Context, det: str, thr: float, limit: int = 500) -> list[dict]:
    w, _, T = split_hours(ctx)
    r = classify(ctx, det, thr, w, T)
    s = ctx.score[det]
    rows = []
    for c, a, b, lab in zip(r["c"], r["a"], r["b"], r["label"], strict=True):
        seg = s[c, a:b + 1]
        pk = int(np.nanargmax(seg))
        rows.append({"cell_id": ctx.cells[c], "start": str(ctx.times[a]), "end": str(ctx.times[b] + pd.Timedelta(hours=1)),
                     "peak": str(ctx.times[a + pk]), "hours": int(b - a + 1), "score": float(seg[pk]), "label": str(lab)})
    rows.sort(key=lambda x: -x["score"])
    return rows[:limit] if limit else rows
