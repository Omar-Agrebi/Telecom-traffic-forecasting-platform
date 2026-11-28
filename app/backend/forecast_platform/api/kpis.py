"""Operations KPIs for the home page: GET /api/datasets/{id}/kpis (last 7 days vs previous 7 days + whole period)."""
from __future__ import annotations

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends
from sqlmodel import Session, select

from ..data import loaders
from ..db.models import Experiment
from ..db.session import get_session
from .util import clean, ready_meta, result_cache

router = APIRouter(tags=["kpis"])

NEAR_CAPACITY = 0.70      # p95 load above this counts as "near capacity"
POOR_RSRP = -105.0        # dBm
SPARK_DAYS = 30
ID, TS = loaders.ID, loaders.TS


def _stamp(meta: dict) -> int:
    try:
        return loaders.series_path(meta).stat().st_mtime_ns
    except OSError:
        return 0


def _f(x) -> float | None:
    if x is None:
        return None
    x = float(x)
    return x if np.isfinite(x) else None


def _load_frame(ds_id: str, meta: dict, cells: pd.DataFrame | None) -> pd.DataFrame:
    num = set(meta.get("numeric_columns", []))
    want = [c for c in ("traffic_mb", "dl_mb", "ul_mb", "active_devices", "avg_rsrp_dbm", "load_pct") if c in num]
    df = loaders.load_series(ds_id, None, columns=want)
    df[ID] = df[ID].astype(str)
    if "load_pct" not in df and cells is not None and "capacity_mbps" in cells and "traffic_mb" in df:
        cap = df[ID].map(cells.set_index(ID)["capacity_mbps"]).to_numpy(float)
        step = float(meta.get("base_freq_seconds", 900))
        df["load_pct"] = df["traffic_mb"].to_numpy(float) * 8 / (cap * step)
    return df


def _window(df: pd.DataFrame, area: pd.Series | None, step: float) -> dict:
    """KPIs of one window (df rows already restricted to it)."""
    out: dict = {"n_slots": int(len(df))}
    if len(df) == 0:
        return out
    n_cells = df[ID].nunique()
    days = max((df[TS].max() - df[TS].min()).total_seconds() / 86400 + step / 86400, step / 86400)
    out["n_cells"] = int(n_cells)
    out["days"] = round(days, 3)
    if "traffic_mb" in df:
        tr = df["traffic_mb"]
        total = float(tr.sum(skipna=True))
        out["traffic_mb"] = total
        out["dl_mb"] = float(df["dl_mb"].sum(skipna=True)) if "dl_mb" in df else None
        out["ul_mb"] = float(df["ul_mb"].sum(skipna=True)) if "ul_mb" in df else None
        out["avg_daily_mb_per_cell"] = total / days / max(n_cells, 1)
        out["availability_pct"] = float(tr.notna().mean() * 100)
        out["outage_slot_pct"] = float(tr.isna().mean() * 100)
        net = df.groupby(TS)["traffic_mb"].sum()
        prof = net.groupby(net.index.hour).mean()
        if prof.sum() > 0:
            out["busy_hour"] = int(prof.idxmax())
            out["busy_hour_share_pct"] = float(prof.max() / prof.sum() * 100)
            out["hourly_profile_mb"] = [float(prof.get(h, 0.0)) for h in range(24)]
    if "active_devices" in df:
        out["mean_active_devices"] = _f(df["active_devices"].mean())
        out["peak_concurrent_devices"] = _f(df.groupby(TS)["active_devices"].sum().max())
    if "avg_rsrp_dbm" in df:
        r = df["avg_rsrp_dbm"]
        out["avg_rsrp_dbm"] = _f(r.mean())
        out["poor_rsrp_pct"] = _f((r[r.notna()] < POOR_RSRP).mean() * 100)
    if "load_pct" in df:
        ld = df[[ID, "load_pct"]].dropna()
        pc = ld.groupby(ID)["load_pct"].quantile(0.95)
        out["p95_load_pct"] = _f(ld["load_pct"].quantile(0.95))
        out["peak_load_pct"] = _f(ld["load_pct"].max())
        out["cells_near_capacity"] = int((pc > NEAR_CAPACITY).sum())
        if area is not None:
            a = ld[ID].map(area).fillna("unknown")
            byarea = []
            for k, g in ld.groupby(a):
                cp = g.groupby(ID)["load_pct"].quantile(0.95)
                byarea.append({"area_type": str(k), "n_cells": int(g[ID].nunique()),
                               "mean_load_pct": _f(g["load_pct"].mean()),
                               "p95_load_pct": _f(g["load_pct"].quantile(0.95)),
                               "peak_load_pct": _f(g["load_pct"].max()),
                               "cells_near_capacity": int((cp > NEAR_CAPACITY).sum())})
            out["load_by_area"] = byarea
    return out


def _delta(cur: dict, prev: dict, key: str) -> float | None:
    a, b = cur.get(key), prev.get(key)
    if a is None or b is None or b == 0:
        return None
    return float(a / b - 1)


def compute_kpis(ds_id: str, meta: dict) -> dict:
    step = float(meta.get("base_freq_seconds", 900))
    cells = loaders.load_cells(ds_id)
    area = None
    if cells is not None and "area_type" in cells:
        area = cells.set_index(ID)["area_type"].astype(str)
    df = _load_frame(ds_id, meta, cells)
    end = df[TS].max() + pd.Timedelta(seconds=step)
    d7, d14 = pd.Timedelta(days=7), pd.Timedelta(days=14)
    m_last = (df[TS] >= end - d7).to_numpy()
    m_prev = ((df[TS] >= end - d14) & (df[TS] < end - d7)).to_numpy()
    last, prev = _window(df[m_last], area, step), _window(df[m_prev], area, step)
    period = _window(df, area, step)

    wow = {k: _delta(last, prev, k) for k in (
        "traffic_mb", "dl_mb", "ul_mb", "avg_daily_mb_per_cell", "mean_active_devices", "peak_concurrent_devices",
        "avg_rsrp_dbm", "poor_rsrp_pct", "p95_load_pct", "peak_load_pct", "availability_pct")}
    if last.get("cells_near_capacity") is not None and prev.get("cells_near_capacity") is not None:
        wow["cells_near_capacity_abs"] = last["cells_near_capacity"] - prev["cells_near_capacity"]

    cells_out: dict = {"busiest": [], "fastest_growing": []}
    if "traffic_mb" in df:
        a = df[m_last].groupby(ID)["traffic_mb"].sum()
        b = df[m_prev].groupby(ID)["traffic_mb"].sum()
        for cid, v in a.nlargest(5).items():
            cells_out["busiest"].append({
                "cell_id": cid, "traffic_mb": float(v), "area_type": None if area is None else area.get(cid),
                "wow": _f(v / b[cid] - 1) if cid in b.index and b[cid] > 0 else None})
        both = pd.DataFrame({"a": a, "b": b}).dropna()
        both = both[both["b"] > 0]
        for cid, v in (both["a"] / both["b"] - 1).nlargest(5).items():
            cells_out["fastest_growing"].append({
                "cell_id": cid, "growth": float(v), "traffic_mb": float(both.loc[cid, "a"]),
                "area_type": None if area is None else area.get(cid)})

    spark: dict = {"dates": []}
    tail = df[df[TS] >= end - pd.Timedelta(days=SPARK_DAYS)]
    if len(tail):
        day = tail[TS].dt.floor("D")
        idx = pd.Index(sorted(day.unique()))
        spark["dates"] = [pd.Timestamp(k).strftime("%Y-%m-%d") for k in idx]

        def series(s: pd.Series) -> list:
            return [_f(x) for x in s.reindex(idx)]

        if "traffic_mb" in tail:
            g = tail["traffic_mb"].groupby(day)
            spark["traffic_mb"] = series(g.sum(min_count=1))
            spark["availability_pct"] = series(g.apply(lambda s: s.notna().mean() * 100))
            nc = tail[ID].nunique()
            spark["avg_daily_mb_per_cell"] = [None if v is None else v / nc for v in spark["traffic_mb"]]
        if "dl_mb" in tail and "ul_mb" in tail:
            dl, ul = tail["dl_mb"].groupby(day).sum(), tail["ul_mb"].groupby(day).sum()
            spark["ul_share_pct"] = series(ul * 100 / (dl + ul))
        if "active_devices" in tail:
            spark["mean_active_devices"] = series(tail["active_devices"].groupby(day).mean())
            conc = tail.groupby(TS)["active_devices"].sum()
            spark["peak_concurrent_devices"] = series(conc.groupby(conc.index.floor("D")).max())
        if "avg_rsrp_dbm" in tail:
            spark["avg_rsrp_dbm"] = series(tail["avg_rsrp_dbm"].groupby(day).mean())
            spark["poor_rsrp_pct"] = series((tail["avg_rsrp_dbm"] < POOR_RSRP).groupby(day).mean() * 100)
        if "load_pct" in tail:
            spark["p95_load_pct"] = series(tail["load_pct"].groupby(day).quantile(0.95))

    gt: dict | None = None
    if meta.get("ground_truth_dir"):
        gt = {}
        lo = end - d7
        for name in ("outages", "anomalies", "events"):
            try:
                g = loaders.load_ground_truth(ds_id, name)
            except Exception:  # noqa: BLE001
                g = None
            if g is None:
                continue
            gt[name] = {"total": int(len(g)),
                        "last7": int(((g["start"] >= lo) & (g["start"] < end)).sum()) if "start" in g else None}
            if name == "outages" and len(g) and "end" in g:
                gt[name]["hours_total"] = float(((g["end"] - g["start"]).dt.total_seconds() / 3600).sum())

    return clean({
        "dataset_id": ds_id,
        "freq_seconds": step,
        "period": {"start": str(df[TS].min()), "end": str(end - pd.Timedelta(seconds=step))},
        "window_end": str(end),
        "thresholds": {"near_capacity_p95_load": NEAR_CAPACITY, "poor_rsrp_dbm": POOR_RSRP},
        "last7": last, "prev7": prev, "all": period, "wow": wow, "cells": cells_out,
        "spark": spark, "ground_truth": gt,
    })


def latest_benchmark(ds_id: str, session: Session) -> dict | None:
    """Best model of the most recent finished experiment on this dataset (reuses the leaderboard endpoint)."""
    from . import experiments
    rows = session.exec(select(Experiment).where(Experiment.dataset_id == ds_id, Experiment.status == "done")
                        .order_by(Experiment.created.desc())).all()
    for row in rows:
        try:
            lb = experiments.get_leaderboard(row.id, "mase", None, session=session)
        except Exception:  # noqa: BLE001
            continue
        ok = [r for r in lb["rows"] if r.get("status") == "done" and r.get("mase") is not None]
        if not ok:
            continue
        best, base_name = ok[0], lb["baseline"]
        base = next((r for r in ok if r["model"] == base_name), None)
        skill = 1 - best["mase"] / base["mase"] if base and base.get("mase") else None
        return {"experiment_id": row.id, "name": row.name, "finished": row.finished, "horizon": lb.get("horizon"),
                "baseline": base_name, "baseline_mase": base.get("mase") if base else None,
                "best_model": best["model"], "family": best.get("family"), "mase": best["mase"],
                "wape": best.get("wape"), "coverage": best.get("coverage"), "skill_vs_baseline": skill,
                "n_models": len(ok),
                "top": [{"model": r["model"], "mase": r["mase"], "family": r.get("family")} for r in ok[:3]]}
    return None


@router.get("/datasets/{ds_id}/kpis")
def get_kpis(ds_id: str, session: Session = Depends(get_session)):
    meta = ready_meta(ds_id)
    body = result_cache.get((f"{ds_id}|kpis", _stamp(meta)), lambda: compute_kpis(ds_id, meta))
    return {**body, "benchmark": clean(latest_benchmark(ds_id, session))}
