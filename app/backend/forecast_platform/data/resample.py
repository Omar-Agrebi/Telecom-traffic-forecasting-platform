"""Resampling of series-format data.

| column type            | aggregation                                                        |
|------------------------|--------------------------------------------------------------------|
| traffic, dl, ul (*_mb) | sum (scaled up for missing slots; NaN if more than half missing)   |
| active_devices         | distinct count from raw data if given, else max of the slot counts |
| rsrp                   | mean                                                               |
| load_pct               | recomputed from traffic and capacity                               |
| temperature            | mean                                                               |
| precipitation          | sum of amounts (cell_view stores mm per hour, repeated per slot)   |
| categoricals           | most specific value (eid > holiday > none; any event wins)         |
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..core.config import FREQS
from .calendar import EVENTS, PERIODS, SPECIAL_DAYS

CATEGORY_ORDER = {
    "special_day": SPECIAL_DAYS,
    "period": PERIODS,
    "local_event": EVENTS,
}
MEAN_COLS = {"avg_rsrp_dbm", "temperature_c"}
MAX_COLS = {"active_devices"}
PRECIP_COLS = {"precip_mm"}


def infer_freq_seconds(ts: pd.Series) -> int:
    """Most common positive spacing between consecutive distinct timestamps, in seconds."""
    u = np.sort(pd.to_datetime(pd.Series(ts).drop_duplicates()).to_numpy())
    if len(u) < 2:
        return 0
    d = np.diff(u).astype("timedelta64[s]").astype(np.int64)
    d = d[d > 0]
    vals, counts = np.unique(d, return_counts=True)
    return int(vals[np.argmax(counts)])


def freq_key_from_seconds(sec: int) -> str | None:
    for k, (_, s, _) in FREQS.items():
        if s == sec:
            return k
    return None


def column_rule(col: str) -> str:
    if col in CATEGORY_ORDER:
        return "category"
    if col == "load_pct":
        return "load"
    if col in MEAN_COLS:
        return "mean"
    if col in MAX_COLS:
        return "max"
    if col in PRECIP_COLS:
        return "precip"
    if col.endswith("_mb") or col.startswith("traffic"):
        return "sum"
    return "mean"


def resample_series(df: pd.DataFrame, freq: str, source_seconds: int | None = None,
                    capacity: pd.Series | None = None,
                    distinct_devices: pd.DataFrame | None = None,
                    id_col: str = "cell_id", time_col: str = "timestamp") -> pd.DataFrame:
    """Aggregate a long series table (one row per id per slot) to `freq`.

    The input should be a complete grid (missing data as NaN). Rows absent from the grid count
    as missing slots too. `capacity` maps id -> capacity_mbps for the load recomputation.
    `distinct_devices`: optional table (id, timestamp at target freq, active_devices) computed
    from raw data, used instead of the max-of-slots proxy.
    """
    alias, target_sec, _ = FREQS[freq]
    if source_seconds is None:
        source_seconds = infer_freq_seconds(df[time_col])
    if source_seconds == target_sec:
        return df.reset_index(drop=True)
    if source_seconds > target_sec:
        raise ValueError(f"cannot resample from {source_seconds}s down to {target_sec}s")
    n_expected = target_sec // source_seconds
    slot_hours = source_seconds / 3600.0

    work = df.copy()
    work["_b"] = pd.to_datetime(work[time_col]).dt.floor(alias)
    keys = [id_col, "_b"]
    cols = [c for c in work.columns if c not in (id_col, time_col, "_b")]
    for c in cols:
        if column_rule(c) == "precip":
            work[c] = work[c].astype("float64") * slot_hours  # mm/h rate -> mm in the slot
    g = work.groupby(keys, observed=True, sort=True)
    out = g.size().rename("_n").to_frame()

    for c in cols:
        rule = column_rule(c)
        if rule == "category":
            order = CATEGORY_ORDER[c]
            rank = pd.Categorical(work[c].astype(str), categories=order).codes.astype(np.int16)
            rank = np.where(rank < 0, 0, rank)  # unknown labels count as the least specific
            r = pd.Series(rank, index=work.index).groupby([work[id_col], work["_b"]], observed=True).max()
            out[c] = pd.Categorical.from_codes(r.to_numpy(), categories=order)
        elif not pd.api.types.is_numeric_dtype(work[c]):
            out[c] = g[c].first()
        elif rule == "sum" or rule == "load":
            continue  # handled below (load is recomputed from the target sum)
        elif rule == "precip":
            out[c] = g[c].sum(min_count=1)
        elif rule == "max":
            out[c] = g[c].max()
        else:
            out[c] = g[c].mean()

    sum_cols = [c for c in cols if column_rule(c) == "sum" and pd.api.types.is_numeric_dtype(work[c])]
    if sum_cols:
        s = g[sum_cols].sum(min_count=1)
        cnt = g[sum_cols].count()
        frac = cnt / n_expected
        scaled = s * (n_expected / cnt.where(cnt > 0))
        scaled = scaled.where(frac >= 0.5)  # more than half missing -> NaN
        # complete periods keep the exact sum (no float drift from the scaling)
        scaled = scaled.where(cnt < n_expected, s)
        for c in sum_cols:
            out[c] = scaled[c]

    out = out.drop(columns="_n").reset_index().rename(columns={"_b": time_col})

    if distinct_devices is not None and "active_devices" in out.columns:
        dd = distinct_devices.rename(columns={"active_devices": "_dd"})
        out = out.merge(dd, on=[id_col, time_col], how="left")
        out["active_devices"] = np.where(out["active_devices"].isna(), np.nan, out["_dd"].fillna(0))
        out = out.drop(columns="_dd")

    if "load_pct" in cols:
        tgt = "traffic_mb" if "traffic_mb" in out.columns else None
        if tgt is not None and capacity is not None:
            cap = out[id_col].astype(str).map(capacity.astype(float))
            out["load_pct"] = (out[tgt] * 8.0 / (cap * target_sec)).astype("float32")
        else:
            out["load_pct"] = g["load_pct"].mean().to_numpy()

    for c in cols:
        if c in out.columns and out[c].dtype == np.float64 and df[c].dtype == np.float32:
            out[c] = out[c].astype(np.float32)
    out[id_col] = out[id_col].astype("category")
    return out[[time_col, id_col] + [c for c in cols if c in out.columns]]
