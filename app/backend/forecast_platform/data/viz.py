"""Aggregations behind the Data page visuals (heatmaps, calendar, map metrics, load, periods, weather, mix, quality).

Everything is a vectorised pandas groupby over the cell_view; the API layer caches the results.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from . import loaders

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
ID = "cell_id"


def _r(x, nd=4):
    return None if x is None or not np.isfinite(x) else round(float(x), nd)


def _list(a, nd=4) -> list:
    a = np.asarray(a, dtype=float)
    out = np.round(a, nd).astype(object)
    out[~np.isfinite(a)] = None
    return out.tolist()


def scope_cells(ds_id: str, cell_ids: list[str] | None, area_type: str | None) -> list[str] | None:
    """Cell ids matching the scope (None = all cells)."""
    if cell_ids:
        return cell_ids
    if area_type:
        static = loaders.load_cells(ds_id)
        if static is None or "area_type" not in static:
            return None
        return static.loc[static["area_type"].astype(str) == area_type, ID].tolist() or ["__none__"]
    return None


def hourly(ds_id: str, meta: dict, cols: list[str], cells: list[str] | None) -> pd.DataFrame:
    sec = meta.get("base_freq_seconds", 3600)
    return loaders.load_series(ds_id, "h" if sec < 3600 else None, columns=cols, cells=cells)


# --------------------------------------------------------------------------- heatmap / calendar / periods

def heatmap(df: pd.DataFrame, tgt: str) -> dict:
    ts = df["timestamp"]
    d = pd.DataFrame({"h": ts.dt.hour.to_numpy(), "w": ts.dt.day_of_week.to_numpy(), "y": df[tgt].to_numpy(float)})
    d = d[np.isfinite(d["y"])]
    m = d.groupby(["w", "h"])["y"].mean().unstack("h").reindex(index=range(7), columns=range(24))
    return {"weekdays": WEEKDAYS, "hours": list(range(24)), "matrix": [_list(r) for r in m.to_numpy(float)],
            "n_cells": int(df[ID].nunique()), "unit": f"mean {tgt} per cell per hourly slot"}


def calendar_daily(df: pd.DataFrame, tgt: str, events: pd.DataFrame | None) -> dict:
    day = df["timestamp"].dt.floor("D").to_numpy()
    n_cells = max(1, int(df[ID].nunique()))
    out = pd.DataFrame({"mb": pd.Series(df[tgt].to_numpy(float), index=day).groupby(level=0).sum(min_count=1) / n_cells})

    def pick(col: str, order: list[str], default: str) -> pd.Series:
        s = pd.Series(df[col].astype(str).to_numpy(), index=day)
        # priority: the first label of `order` present on the day, else default
        res = pd.Series(default, index=out.index, dtype=object)
        for lab in reversed(order):
            has = (s == lab).groupby(level=0).any().reindex(out.index).fillna(False)
            res[has.to_numpy()] = lab
        return res

    out["special_day"] = pick("special_day", ["eid", "holiday"], "none") if "special_day" in df else "none"
    out["period"] = pick("period", ["ramadan", "summer", "school_break"], "normal") if "period" in df else "normal"
    ev_by_day: dict[str, int] = {}
    n_ev = 0
    if events is not None and len(events):
        n_ev = len(events)
        for r in events.itertuples():
            for dd in pd.date_range(r.start.floor("D"), r.end.floor("D")):
                k = dd.strftime("%Y-%m-%d")
                ev_by_day[k] = ev_by_day.get(k, 0) + 1
    days = []
    for ts_, r in out.iterrows():
        k = pd.Timestamp(ts_).strftime("%Y-%m-%d")
        days.append({"date": k, "mb": _r(r["mb"], 2), "special_day": r["special_day"], "period": r["period"],
                     "events": ev_by_day.get(k, 0)})
    return {"n_cells": n_cells, "unit": f"mean {tgt} per cell per day", "days": days, "n_events": n_ev}


def period_profiles(df: pd.DataFrame, tgt: str) -> dict:
    ts = df["timestamp"]
    base = pd.DataFrame({"h": ts.dt.hour.to_numpy(), "wk": ts.dt.day_of_week.to_numpy() >= 5, "y": df[tgt].to_numpy(float)})
    base["period"] = df["period"].astype(str).to_numpy() if "period" in df else "normal"
    base["special"] = df["special_day"].astype(str).to_numpy() if "special_day" in df else "none"
    base = base[np.isfinite(base["y"])]
    groups: dict[str, pd.DataFrame] = {p: base[base["period"] == p] for p in sorted(base["period"].unique())}
    normal = base[(base["period"] == "normal") & (base["special"] == "none")]
    groups["normal_weekday"] = normal[~normal["wk"]]
    groups["normal_weekend"] = normal[normal["wk"]]
    for s in ("holiday", "eid"):
        groups[s] = base[base["special"] == s]
    out = {}
    for k, g in groups.items():
        if g.empty:
            continue
        m = g.groupby("h")["y"].mean().reindex(range(24))
        out[k] = {"mean": _list(m.to_numpy()), "n_slots": int(len(g)), "daily_mean": _r(m.sum())}
    return {"hours": list(range(24)), "unit": f"mean {tgt} per cell per hourly slot", "profiles": out}


# --------------------------------------------------------------------------- weather

def weather_impact(df: pd.DataFrame, tgt: str) -> dict:
    """Traffic relative to its typical level (same cell, month, hour, weekend flag), binned by temperature / rain."""
    ts = df["timestamp"]
    d = pd.DataFrame({"c": df[ID].astype(str).to_numpy(), "m": ts.dt.month.to_numpy(), "h": ts.dt.hour.to_numpy(),
                      "wk": ts.dt.day_of_week.to_numpy() >= 5, "y": df[tgt].to_numpy(float),
                      "t": df["temperature_c"].to_numpy(float), "p": df["precip_mm"].to_numpy(float)})
    d = d[np.isfinite(d["y"]) & np.isfinite(d["t"]) & np.isfinite(d["p"])]
    base = d.groupby(["c", "m", "h", "wk"])["y"].transform("mean")
    ok = base > 0
    d = d[ok].copy()
    d["ratio"] = d["y"] / base[ok]
    out: dict = {"unit": "traffic relative to the same cell, month, hour and weekday/weekend (1.0 = typical)",
                 "temperature": [], "rain": []}
    if d.empty:
        return out
    edges = np.arange(np.floor(d["t"].min() / 3) * 3, np.ceil(d["t"].max() / 3) * 3 + 3, 3)
    d["tb"] = pd.cut(d["t"], edges, right=False)
    d["aft"] = d["h"].between(12, 18)
    for b, g in d.groupby("tb", observed=True):
        if len(g) < 30:
            continue
        a = g[g["aft"]]
        out["temperature"].append({"lo": float(b.left), "hi": float(b.right), "n": int(len(g)), "ratio": _r(g["ratio"].mean()),
                                   "ratio_afternoon": _r(a["ratio"].mean()) if len(a) >= 30 else None})
    rb = pd.cut(d["p"], [-1, 0.0, 0.2, 1, 3, 1e9], labels=["dry", "0-0.2 mm", "0.2-1 mm", "1-3 mm", ">3 mm"])
    for b, g in d.groupby(rb, observed=True):
        if len(g) >= 30:
            out["rain"].append({"label": str(b), "n": int(len(g)), "ratio": _r(g["ratio"].mean())})
    return out


# --------------------------------------------------------------------------- cell metrics + load

def cell_metrics(ds_id: str, meta: dict) -> dict:
    num = set(meta.get("numeric_columns", []))
    tgt = meta.get("default_target") or "traffic_mb"
    static = loaders.load_cells(ds_id)
    cols = [c for c in (tgt, "load_pct", "avg_rsrp_dbm") if c in num]
    df = loaders.load_series(ds_id, None, columns=cols)
    key = df[ID].astype(str).to_numpy()
    g = df.groupby(key)
    m = pd.DataFrame({"mean_traffic": g[tgt].mean(), "missing_pct": df[tgt].isna().groupby(key).mean()})
    if "load_pct" in cols:
        m["mean_load"] = g["load_pct"].mean()
        m["p95_load"] = g["load_pct"].quantile(0.95)
        m["max_load"] = g["load_pct"].max()
    if "avg_rsrp_dbm" in cols:
        m["avg_rsrp"] = g["avg_rsrp_dbm"].mean()
    m = m.rename_axis(ID).reset_index()
    if static is not None:
        m = static.merge(m, on=ID, how="left")
    m = m.astype(object).where(m.notna(), None)
    return {"target": tgt,
            "unit": {"mean_traffic": f"mean {tgt} per base slot", "load": "fraction of capacity (1.0 = 100%)",
                     "avg_rsrp": "dBm", "missing_pct": "fraction of slots with NaN (outage)"},
            "cells": m.to_dict("records")}


def load_distribution(ds_id: str, meta: dict) -> dict:
    if "load_pct" not in meta.get("numeric_columns", []):
        return {"available": False, "areas": {}, "histogram_edges": [], "ranked": []}
    static = loaders.load_cells(ds_id)
    df = loaders.load_series(ds_id, None, columns=["load_pct"])
    area_of = (static.set_index(ID)["area_type"].astype(str)
               if static is not None and "area_type" in static else pd.Series(dtype=str))
    df["area"] = df[ID].astype(str).map(area_of).fillna("unknown").to_numpy()
    df = df[df["load_pct"].notna()]
    edges = np.linspace(0, max(0.1, float(df["load_pct"].quantile(0.999))), 41)
    areas = {}
    for a, g in df.groupby("area"):
        v = g["load_pct"].to_numpy(float)
        q = np.percentile(v, [5, 25, 50, 75, 95, 99])
        areas[a] = {"n_cells": int(g[ID].nunique()), "n": int(len(v)), "mean": _r(v.mean(), 5), "max": _r(v.max(), 5),
                    "box": _list(q, 5),  # p5, p25, p50, p75, p95, p99
                    "histogram": np.histogram(np.clip(v, 0, edges[-1]), bins=edges)[0].astype(int).tolist()}
    cm = cell_metrics(ds_id, meta)["cells"]
    keys = ("cell_id", "area_type", "band", "capacity_mbps", "mean_load", "p95_load", "max_load")
    ranked = sorted([{k: c.get(k) for k in keys} for c in cm if c.get("p95_load") is not None],
                    key=lambda r: -r["p95_load"])
    return {"available": True, "histogram_edges": _list(edges, 5), "areas": areas, "ranked": ranked}


# --------------------------------------------------------------------------- device / service mix

def mix(files: list[Path]) -> dict:
    cols = ["timestamp", "device_type", "service_type", "dl_mb", "ul_mb"]
    dev, svc = [], []
    seen_days: set = set()
    for f in files:
        t = pd.read_parquet(f, columns=cols)
        t["mb"] = t["dl_mb"].astype("float64") + t["ul_mb"].astype("float64")
        t["hour"] = t["timestamp"].dt.hour
        seen_days.update(t["timestamp"].dt.floor("D").unique().tolist())
        dev.append(t.groupby(["hour", "device_type"], observed=True)["mb"].sum())
        svc.append(t.groupby(["hour", "service_type"], observed=True)["mb"].sum())
        del t

    def pivot(parts):
        s = pd.concat(parts).groupby(level=[0, 1]).sum()
        m = s.unstack(1).reindex(range(24)).fillna(0.0)
        return {str(c): _list(m[c].to_numpy(), 2) for c in m.columns}

    return {"sample_files": [f.name for f in files], "n_days": len(seen_days), "hours": list(range(24)),
            "unit": "total MB in the sampled months", "by_device_type": pivot(dev), "by_service_type": pivot(svc)}


# --------------------------------------------------------------------------- quality

def quality(ds_id: str, meta: dict) -> dict:
    tgt = meta.get("default_target") or "traffic_mb"
    df = loaders.load_series(ds_id, None, columns=[tgt])
    miss = df[tgt].isna().groupby(df[ID].astype(str).to_numpy()).mean()
    available = bool(meta.get("ground_truth_dir"))
    out_df = loaders.load_ground_truth(ds_id, "outages") if available else None
    an_df = loaders.load_ground_truth(ds_id, "anomalies") if available else None
    static = loaders.load_cells(ds_id)
    area_of = (static.set_index(ID)["area_type"].astype(str).to_dict()
               if static is not None and "area_type" in static else {})
    per = pd.DataFrame({"missing_pct": miss})
    per.index.name = ID
    per["n_outages"], per["outage_hours"], per["n_anomalies"] = 0, 0.0, 0
    outages, anomalies, by_day = [], [], []
    if out_df is not None and len(out_df):
        o = out_df.copy()
        o["hours"] = (o["end"] - o["start"]).dt.total_seconds() / 3600
        outages = [{"cell_id": r.cell_id, "start": r.start.isoformat(), "end": r.end.isoformat(), "hours": _r(r.hours, 2)}
                   for r in o.sort_values("start").itertuples()]
        g = o.groupby(ID).agg(n=("hours", "size"), h=("hours", "sum"))
        idx = g.index.intersection(per.index)
        per.loc[idx, "n_outages"] = g.loc[idx, "n"]
        per.loc[idx, "outage_hours"] = g.loc[idx, "h"]
        bd = o.groupby(o["start"].dt.floor("D")).agg(n=("hours", "size"), hours=("hours", "sum"))
        by_day = [{"date": i.strftime("%Y-%m-%d"), "n": int(r.n), "hours": _r(r.hours, 2)} for i, r in bd.iterrows()]
    if an_df is not None and len(an_df):
        anomalies = [{"cell_id": r.cell_id, "start": r.start.isoformat(), "end": r.end.isoformat(), "factor": _r(r.factor, 2)}
                     for r in an_df.sort_values("start").itertuples()]
        g = an_df.groupby(ID).size()
        idx = g.index.intersection(per.index)
        per.loc[idx, "n_anomalies"] = g.loc[idx]
    per = per.reset_index()
    per["area_type"] = per[ID].map(area_of)
    return {"available": available, "outages": outages, "anomalies": anomalies, "outages_by_day": by_day,
            "start": str(df["timestamp"].min()), "end": str(df["timestamp"].max()),
            "per_cell": [{"cell_id": r[ID], "area_type": r["area_type"] if isinstance(r["area_type"], str) else None,
                          "missing_pct": _r(r["missing_pct"], 5), "n_outages": int(r["n_outages"]),
                          "outage_hours": _r(r["outage_hours"], 2), "n_anomalies": int(r["n_anomalies"])}
                         for r in per.to_dict("records")]}
