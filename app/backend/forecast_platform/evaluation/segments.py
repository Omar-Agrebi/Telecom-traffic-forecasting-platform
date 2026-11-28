"""Segment labels for every forecast point, so metrics can be broken down."""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..data.calendar import load_calendar

SEGMENTS = ["area_type", "period", "special_day", "event", "peak", "horizon", "anomaly"]
PEAK_HOURS = (19, 23)  # 19:00-23:00 -> hours 19, 20, 21, 22


def horizon_bucket(hours_ahead: np.ndarray) -> np.ndarray:
    bins = [0, 6, 12, 24, 48, 168, np.inf]
    labels = np.array(["1-6 h", "7-12 h", "13-24 h", "25-48 h", "49-168 h", ">168 h"], dtype=object)
    idx = np.searchsorted(bins, hours_ahead, side="left") - 1
    return labels[np.clip(idx, 0, len(labels) - 1)]


def _in_windows(uid: np.ndarray, ds: np.ndarray, windows: pd.DataFrame | None) -> np.ndarray:
    out = np.zeros(len(uid), dtype=bool)
    if windows is None or windows.empty:
        return out
    s = pd.Series(np.arange(len(uid)))
    frame = pd.DataFrame({"uid": uid, "ds": ds, "i": s})
    for cid, w in windows.groupby("cell_id"):
        f = frame[frame["uid"] == cid]
        if f.empty:
            continue
        t = f["ds"].to_numpy()
        hit = np.zeros(len(f), dtype=bool)
        for a, b in zip(w["start"].to_numpy(), w["end"].to_numpy()):
            hit |= (t >= a) & (t < b)
        out[f["i"].to_numpy()[hit]] = True
    return out


def annotate(points: pd.DataFrame, step_seconds: int, static: pd.DataFrame | None = None,
             events_col: pd.Series | None = None, anomalies: pd.DataFrame | None = None) -> pd.DataFrame:
    """Add segment columns. `points` needs unique_id, ds, origin; `events_col` aligned local_event."""
    cal = load_calendar()
    out = points.copy()
    ds = pd.to_datetime(out["ds"])
    out["period"] = cal.period(ds)
    out["special_day"] = cal.special_day(ds)
    hours = ds.dt.hour.to_numpy()
    out["peak"] = np.where((hours >= PEAK_HOURS[0]) & (hours < PEAK_HOURS[1]), "peak", "off-peak")
    step = ((ds - pd.to_datetime(out["origin"])).dt.total_seconds().to_numpy() // step_seconds).astype(int) + 1
    out["step"] = step
    out["horizon"] = horizon_bucket(step * step_seconds / 3600.0)
    if events_col is not None:
        out["event"] = np.where(events_col.astype(str).to_numpy() != "none", "event", "no event")
    else:
        out["event"] = "no event"
    if static is not None and "area_type" in static.columns:
        m = static.set_index("unique_id")["area_type"].astype(str)
        out["area_type"] = out["unique_id"].map(m).fillna("unknown")
    else:
        out["area_type"] = "unknown"
    out["anomaly"] = np.where(_in_windows(out["unique_id"].to_numpy(), ds.to_numpy(), anomalies),
                              "anomaly window", "normal")
    for c in SEGMENTS:
        out[c] = out[c].astype("category")
    return out


def parse_segment(segment: str | None) -> tuple[str, str] | None:
    """'period:ramadan' -> ('period', 'ramadan'); None/'all' -> None."""
    if not segment or segment == "all":
        return None
    if ":" not in segment:
        raise ValueError("segment must look like '<dimension>:<value>', e.g. period:ramadan")
    k, v = segment.split(":", 1)
    if k not in SEGMENTS:
        raise ValueError(f"unknown segment dimension {k}; one of {SEGMENTS}")
    return k, v


def filter_segment(points: pd.DataFrame, segment: str | None) -> pd.DataFrame:
    s = parse_segment(segment)
    if s is None:
        return points
    return points[points[s[0]].astype(str) == s[1]]
