"""Dataset endpoints."""
from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile
from pydantic import BaseModel
from sqlmodel import Session, select

from ..core.config import FREQS, settings
from ..data import loaders
from ..data.calendar import load_calendar
from ..data.upload import UploadError, accept_upload, read_validation, stage_upload
from ..db.models import Dataset, Experiment
from ..db.session import get_session
from .util import bad, clean, col_values, dataset_meta, ready_meta, records, result_cache, split_csv

router = APIRouter(tags=["datasets"])

MAX_POINTS = 5000
ADDITIVE = {"traffic_mb", "dl_mb", "ul_mb", "precip_mm"}
COARSER = [("1h", 3600), ("3h", 10800), ("6h", 21600), ("12h", 43200), ("1D", 86400), ("7D", 604800)]
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


class DatasetOut(BaseModel):
    id: str
    name: str
    kind: str
    status: str
    n_series: int
    n_rows: int | None = None
    start: str | None = None
    end: str | None = None
    base_freq: str | None = None
    created: str | None = None
    default_target: str | None = None
    numeric_columns: list[str] = []
    categorical_columns: list[str] = []
    has_raw: bool = False
    has_ground_truth: bool = False
    has_cells: bool = False


def dataset_out(meta: dict) -> DatasetOut:
    return DatasetOut(
        id=meta["id"], name=meta.get("name", meta["id"]), kind=meta.get("kind", ""), status=meta.get("status", "ready"),
        n_series=int(meta.get("n_series", 0)), n_rows=meta.get("n_rows"), start=meta.get("start"), end=meta.get("end"),
        base_freq=meta.get("base_freq"), created=meta.get("created"), default_target=meta.get("default_target"),
        numeric_columns=meta.get("numeric_columns", []), categorical_columns=meta.get("categorical_columns", []),
        has_raw=bool(meta.get("raw_glob")), has_ground_truth=bool(meta.get("ground_truth_dir")),
        has_cells=bool(meta.get("cells_path")))


def sync_datasets(session: Session) -> list[dict]:
    """Mirror the dataset folders (meta.json) into the Dataset table. Returns the metas."""
    metas = loaders.list_datasets()
    ids = {m["id"] for m in metas}
    existing = {d.id: d for d in session.exec(select(Dataset)).all()}
    for m in metas:
        row = existing.get(m["id"]) or Dataset(id=m["id"])
        row.name, row.kind, row.status = m.get("name", m["id"]), m.get("kind", ""), m.get("status", "ready")
        row.n_series, row.start, row.end = int(m.get("n_series", 0)), m.get("start"), m.get("end")
        row.base_freq, row.created = m.get("base_freq"), m.get("created")
        session.add(row)
    for i, row in existing.items():
        if i not in ids:
            session.delete(row)
    session.commit()
    return metas


def _stamp(meta: dict) -> int:
    try:
        return loaders.series_path(meta).stat().st_mtime_ns
    except OSError:
        return 0


def _target(meta: dict, target: str | None) -> str:
    t = target or meta.get("default_target") or "traffic_mb"
    if t not in meta.get("numeric_columns", []):
        bad(f"unknown target column {t!r}; numeric columns: {meta.get('numeric_columns', [])}")
    return t


# --------------------------------------------------------------------------- list / CRUD

@router.get("/datasets", response_model=list[DatasetOut])
def list_datasets(response: Response, session: Session = Depends(get_session)):
    from . import system
    if system.STATE["builtin_error"]:
        response.headers["X-Builtin-Dataset-Error"] = system.STATE["builtin_error"].encode("ascii", "replace").decode()
    return [dataset_out(m) for m in sync_datasets(session)]


@router.post("/datasets/upload")
def upload_dataset(file: UploadFile = File(...), cells_file: UploadFile | None = File(None),
                   name: str | None = Form(None), session: Session = Depends(get_session)):
    tmp = settings.cache_dir / "uploads" / uuid.uuid4().hex
    tmp.mkdir(parents=True, exist_ok=True)
    try:
        def save(u: UploadFile) -> Path:
            fn = Path(u.filename or "upload.csv").name
            p = tmp / fn
            limit = settings.upload_limit_mb * 1_000_000
            n = 0
            with open(p, "wb") as f:
                while chunk := u.file.read(1 << 20):
                    n += len(chunk)
                    if n > limit:
                        bad(f"file is larger than the {settings.upload_limit_mb} MB limit", 413)
                    f.write(chunk)
            return p

        main_p = save(file)
        cells_p = save(cells_file) if cells_file is not None and cells_file.filename else None
        label = (name or Path(file.filename or "upload").stem or "upload").strip()
        try:
            meta = stage_upload(main_p, label, cells_p)
        except UploadError as e:
            bad(str(e))
        except Exception as e:  # noqa: BLE001
            bad(f"could not read the file: {type(e).__name__}: {e}")
        sync_datasets(session)
        return {"dataset": dataset_out(meta).model_dump(), "validation": clean(read_validation(meta["id"]))}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@router.get("/datasets/{ds_id}", response_model=DatasetOut)
def get_dataset(ds_id: str):
    return dataset_out(dataset_meta(ds_id))


@router.post("/datasets/{ds_id}/accept", response_model=DatasetOut)
def accept(ds_id: str, session: Session = Depends(get_session)):
    dataset_meta(ds_id)
    try:
        meta = accept_upload(ds_id)
    except UploadError as e:
        bad(str(e), 409)
    sync_datasets(session)
    return dataset_out(meta)


@router.delete("/datasets/{ds_id}")
def delete_dataset(ds_id: str, session: Session = Depends(get_session)):
    dataset_meta(ds_id)
    if ds_id == loaders.BUILTIN_ID:
        bad("the built-in dataset cannot be deleted", 403)
    busy = session.exec(select(Experiment).where(Experiment.dataset_id == ds_id,
                                                 Experiment.status.in_(["queued", "running"]))).first()
    if busy:
        bad(f"experiment {busy.id} is {busy.status} on this dataset; cancel it first", 409)
    loaders.delete_dataset(ds_id)
    sync_datasets(session)
    return {"deleted": ds_id}


@router.get("/datasets/{ds_id}/validation")
def validation(ds_id: str):
    dataset_meta(ds_id)
    return clean(read_validation(ds_id))


# --------------------------------------------------------------------------- cells

@router.get("/datasets/{ds_id}/cells")
def cells(ds_id: str):
    meta = ready_meta(ds_id)

    def build():
        static = loaders.load_cells(ds_id)
        base_sec = meta.get("base_freq_seconds", 3600)
        freq = "h" if base_sec < 3600 else None
        num = set(meta.get("numeric_columns", []))
        tgt = meta.get("default_target") or "traffic_mb"
        cols = [c for c in (tgt, "load_pct") if c in num]
        stats = pd.DataFrame()
        if cols:
            df = loaders.load_series(ds_id, freq, columns=cols)
            g = df.groupby("cell_id", observed=True)
            stats = pd.DataFrame({"mean_traffic": g[tgt].mean()})
            if "load_pct" in cols:
                stats["mean_load_pct"] = g["load_pct"].mean()
                stats["max_load_pct"] = g["load_pct"].max()
            elif static is not None and "capacity_mbps" in static:
                cap = static.set_index("cell_id")["capacity_mbps"]
                step = 3600 if freq == "h" else base_sec
                ld = df[tgt].to_numpy() * 8 / (df["cell_id"].astype(str).map(cap).to_numpy(float) * step)
                gg = pd.Series(ld).groupby(df["cell_id"].astype(str).to_numpy())
                stats["mean_load_pct"] = gg.mean().reindex(stats.index.astype(str)).to_numpy()
                stats["max_load_pct"] = gg.max().reindex(stats.index.astype(str)).to_numpy()
            stats.index = stats.index.astype(str)
            stats = stats.reset_index().rename(columns={"index": "cell_id"})
        if static is None:
            out = stats if len(stats) else pd.DataFrame({"cell_id": []})
        else:
            out = static.merge(stats, on="cell_id", how="left") if len(stats) else static
        return {"dataset_id": ds_id, "target": tgt, "freq": freq or meta.get("base_freq"),
                "units": {"mean_traffic": f"mean {tgt} per hourly slot", "load_pct": "fraction (1.0 = 100% of capacity)"},
                "cells": records(out)}

    return result_cache.get((f"{ds_id}|cells", _stamp(meta)), build)


# --------------------------------------------------------------------------- series

def _aggregate(df: pd.DataFrame, cols: list[str], alias: str) -> pd.DataFrame:
    parts = []
    for cid, g in df.groupby("cell_id", observed=True):
        g = g.set_index("timestamp")
        out = pd.DataFrame(index=g[cols[0]].resample(alias).sum(min_count=1).index)
        for c in cols:
            s = g[c]
            if pd.api.types.is_numeric_dtype(s):
                r = s.resample(alias)
                out[c] = r.sum(min_count=1) if c in ADDITIVE else r.mean()
            else:
                s = s.astype(object).where(s.astype(str) != "none", None)
                out[c] = s.resample(alias).first().fillna("none")
        out["cell_id"] = str(cid)
        parts.append(out.reset_index())
    return pd.concat(parts, ignore_index=True) if parts else df


@router.get("/datasets/{ds_id}/series")
def series(ds_id: str, cell_id: list[str] = Query(...), start: str | None = None, end: str | None = None,
           freq: str | None = None, columns: str | None = None, max_points: int = Query(MAX_POINTS, ge=100, le=100_000)):
    meta = ready_meta(ds_id)
    cell_ids = split_csv(cell_id) or []
    if not cell_ids or len(cell_ids) > 50:
        bad("give between 1 and 50 cell_id values")
    cols = split_csv(columns) or [meta.get("default_target") or "traffic_mb"]
    known = set(meta.get("numeric_columns", [])) | set(meta.get("categorical_columns", []))
    unknown = [c for c in cols if c not in known]
    if unknown:
        bad(f"unknown column(s) {unknown}; available: {sorted(known)}")
    base_sec = meta["base_freq_seconds"]
    if freq is not None:
        if freq not in FREQS:
            bad(f"freq must be one of {list(FREQS)}")
        if FREQS[freq][1] < base_sec:
            bad(f"freq {freq} is finer than the dataset's base frequency {meta['base_freq']}")
    try:
        t0 = pd.Timestamp(start) if start else None
        t1 = pd.Timestamp(end) if end else None
    except Exception:  # noqa: BLE001
        bad("start/end must be ISO dates, e.g. 2026-09-01")
    alias = FREQS[freq][0] if freq else None
    cache = loaders.dataset_dir(ds_id) / f"series_{freq}.parquet"
    base_key = meta.get("base_freq")
    use_cached = freq is not None and freq != base_key and cache.exists()
    try:
        df = loaders.load_series(ds_id, freq if (use_cached or freq == base_key) else None, columns=cols,
                                 cells=cell_ids, start=t0, end=t1)
    except Exception as e:  # noqa: BLE001
        bad(f"could not read the series: {type(e).__name__}: {e}", 422)
    present = set(df["cell_id"].astype(str).unique())
    missing = [c for c in cell_ids if c not in present]
    if len(present) == 0:
        bad(f"no data for cell(s) {cell_ids[:5]} in this range", 404)
    cur_sec = FREQS[freq][1] if (use_cached or freq == base_key) and freq else base_sec
    note = None
    agg_alias, agg_from = None, None
    if freq and not use_cached and freq != base_key:
        agg_alias, agg_from = alias, cur_sec
        df = _aggregate(df, cols, alias)
        cur_sec = FREQS[freq][1]
    n_max = int(df.groupby("cell_id", observed=True).size().max())
    n_before = n_max
    if n_max > max_points:
        for al, sec in COARSER:
            if sec <= cur_sec:
                continue
            span = (df["timestamp"].max() - df["timestamp"].min()).total_seconds()
            if span / sec + 1 <= max_points:
                agg_alias, cur_sec = al, sec
                break
        else:
            agg_alias, cur_sec = COARSER[-1]
        df = _aggregate(df, cols, agg_alias)
        note = (f"downsampled from {n_before} points per series to at most {max_points}: "
                f"re-aggregated to {agg_alias} (sum for traffic/volume columns, mean for the others)")
    out = {}
    for cid, g in df.groupby("cell_id", observed=True):
        g = g.sort_values("timestamp")
        out[str(cid)] = {"timestamp": col_values(g["timestamp"]), **{c: col_values(g[c]) for c in cols}}
    eff = next((k for k, v in FREQS.items() if v[1] == cur_sec), None) or next(
        (al for al, sec in COARSER if sec == cur_sec), f"{cur_sec}s")
    return {"dataset_id": ds_id, "cell_ids": list(out), "missing_cells": missing, "columns": cols,
            "base_freq": meta.get("base_freq"), "freq": eff,
            "downsample": {"applied": note is not None, "points_before": n_before, "note": note},
            "aggregation_note": (f"aggregated on the fly from {agg_from}s to {agg_alias}" if agg_alias and not note
                                 else None),
            "series": out}


# --------------------------------------------------------------------------- profiles

@router.get("/datasets/{ds_id}/profiles")
def profiles(ds_id: str, by: str = Query("period", pattern="^(period|weekday)$"), cell_id: str | None = None,
             target: str | None = None, period: str | None = None):
    meta = ready_meta(ds_id)
    tgt = _target(meta, target)
    if meta.get("base_freq_seconds", 3600) > 3600:
        bad("profiles by hour need hourly or finer data")
    cell_list = split_csv(cell_id)

    def build():
        base_sec = meta["base_freq_seconds"]
        cols = [tgt] + (["period"] if "period" in meta.get("categorical_columns", []) else [])
        if cell_list:
            df = loaders.load_series(ds_id, "h" if base_sec < 3600 else None, columns=cols, cells=cell_list)
            if df.empty:
                bad(f"unknown cell(s) {cell_list[:5]}", 404)
        else:
            df = loaders.load_series(ds_id, "h" if base_sec < 3600 else None, columns=cols)
        ts = df["timestamp"]
        per = np.asarray(df["period"] if "period" in df else load_calendar().period(ts)).astype(str)
        d = pd.DataFrame({"hour": ts.dt.hour.to_numpy(), "weekday": ts.dt.day_of_week.to_numpy(),
                          "period": per, "y": df[tgt].to_numpy(float)})
        d = d[np.isfinite(d["y"])]
        scope = {"cells": cell_list or "all", "target": tgt, "unit": f"mean {tgt} per cell per hourly slot"}
        if by == "period":
            g = d.groupby(["period", "hour"])["y"].agg(["mean", "count"]).reset_index()
            profs = {p: {"hour": list(range(24)), "mean": [None] * 24, "n_slots": [0] * 24}
                     for p in sorted(g["period"].unique())}
            for r in g.itertuples():
                profs[r.period]["mean"][r.hour] = round(float(r.mean), 4)
                profs[r.period]["n_slots"][r.hour] = int(r.count)
            return {"by": "period", **scope, "profiles": profs}
        if period:
            d = d[d["period"] == period]
            if d.empty:
                bad(f"no data for period {period!r}", 404)
        m = d.groupby(["weekday", "hour"])["y"].mean().unstack("hour").reindex(index=range(7), columns=range(24))
        return {"by": "weekday", **scope, "period": period, "weekdays": WEEKDAYS, "hours": list(range(24)),
                "matrix": clean(np.round(m.to_numpy(float), 4).tolist())}

    return result_cache.get((f"{ds_id}|profiles|{by}|{cell_list}|{tgt}|{period}", _stamp(meta)), build)


# --------------------------------------------------------------------------- devices

def _raw_files(meta: dict) -> list[Path]:
    g = meta.get("raw_glob")
    if not g:
        return []
    return sorted(Path(g).parent.glob(Path(g).name))


def _pick_months(files: list[Path]) -> list[Path]:
    want = ["2026-03", "2026-09"]  # one Ramadan/Eid month, one normal month
    sel = [f for f in files if any(w in f.name for w in want)]
    return sel if sel else files[:1] + files[-1:]


def compute_devices_summary(files: list[Path]) -> dict:
    cols = ["device_id", "device_type", "service_type", "timestamp", "dl_mb", "ul_mb", "active_sec"]
    dd_dev, dd_svc, tot_dev, tot_svc, tot_x = [], [], [], [], []
    n_rows = 0
    for f in files:
        t = pd.read_parquet(f, columns=cols)
        n_rows += len(t)
        t["mb"] = (t["dl_mb"].astype("float64") + t["ul_mb"].astype("float64"))
        t["day"] = t["timestamp"].dt.floor("D")
        dtype_of = t.groupby("device_id", observed=True)["device_type"].first()
        dev_day = t.groupby(["device_id", "day"], observed=True)["mb"].sum().reset_index()
        dev_day["device_type"] = dev_day["device_id"].map(dtype_of).astype(str)
        dd_dev.append(dev_day[["device_type", "mb"]])
        svc_day = t.groupby(["device_id", "day", "service_type"], observed=True)["mb"].sum().reset_index()
        svc_day["service_type"] = svc_day["service_type"].astype(str)
        dd_svc.append(svc_day[["service_type", "mb"]])
        a = t.groupby("device_type", observed=True)[["mb", "active_sec"]].sum()
        tot_dev.append(a)
        tot_svc.append(t.groupby("service_type", observed=True)[["mb", "active_sec"]].sum())
        tot_x.append(t.groupby(["device_type", "service_type"], observed=True)[["mb", "active_sec"]].sum())
        del t
    edges = np.logspace(-3, 5, 41)
    qs = [("p10", 10), ("p25", 25), ("p50", 50), ("p75", 75), ("p90", 90), ("p99", 99)]

    def dist(frames, key):
        df = pd.concat(frames, ignore_index=True)
        out = {}
        for k, g in df.groupby(key):
            v = g["mb"].to_numpy(float)
            out[str(k)] = {"n_device_days": int(len(v)), "mean_mb": round(float(v.mean()), 4),
                           "percentiles_mb": {n: round(float(np.percentile(v, q)), 4) for n, q in qs},
                           "histogram": {"edges_mb": [round(float(e), 5) for e in edges],
                                         "counts": np.histogram(v, bins=edges)[0].astype(int).tolist()}}
        return out

    def rate(frames, level):
        df = pd.concat(frames).groupby(level=level, observed=True).sum()
        return {(k if isinstance(k, str) else "|".join(map(str, k))): round(float(r.mb / r.active_sec * 60), 4)
                for k, r in df.iterrows() if r.active_sec > 0}

    return {"sample_files": [f.name for f in files], "n_rows": int(n_rows),
            "note": "sampled months only (the raw table has about 42M rows); device-days with traffic only",
            "usage_mb_per_device_day": {"by_device_type": dist(dd_dev, "device_type"),
                                        "by_service_type": dist(dd_svc, "service_type")},
            "mb_per_active_minute": {"by_device_type": rate(tot_dev, 0), "by_service_type": rate(tot_svc, 0),
                                     "by_device_and_service": rate(tot_x, [0, 1])}}


@router.get("/datasets/{ds_id}/devices/summary")
def devices_summary(ds_id: str, refresh: bool = False):
    meta = ready_meta(ds_id)
    files = _raw_files(meta)
    if not files:
        bad("device summary needs the raw device-level table, which this dataset does not have", 404)
    cache = loaders.dataset_dir(ds_id) / "devices_summary.json"
    if cache.exists() and not refresh:
        return json.loads(cache.read_text(encoding="utf-8"))
    res = compute_devices_summary(_pick_months(files))
    cache.write_text(json.dumps(res), encoding="utf-8")
    return res


# --------------------------------------------------------------------------- ground truth

@router.get("/datasets/{ds_id}/events")
def ground_truth(ds_id: str, cell_id: str | None = None, start: str | None = None, end: str | None = None):
    meta = ready_meta(ds_id)
    out = {"dataset_id": ds_id, "available": bool(meta.get("ground_truth_dir"))}
    cl = split_csv(cell_id)
    try:
        t0, t1 = (pd.Timestamp(start) if start else None), (pd.Timestamp(end) if end else None)
    except Exception:  # noqa: BLE001
        bad("start/end must be ISO dates")
    for name in ("events", "outages", "anomalies"):
        df = loaders.load_ground_truth(ds_id, name) if out["available"] else None
        if df is None:
            out[name] = []
            continue
        if cl:
            df = df[df["cell_id"].isin(cl)]
        if t0 is not None:
            df = df[df["end"] >= t0]
        if t1 is not None:
            df = df[df["start"] <= t1]
        out[name] = records(df)
    return out



# --------------------------------------------------------------------------- data-page visuals (aggregated, cached)

def _viz_scope(ds_id: str, cell_id: str | None, area_type: str | None) -> tuple[list[str] | None, dict]:
    from ..data import viz
    cl = viz.scope_cells(ds_id, split_csv(cell_id), area_type)
    return cl, {"cells": split_csv(cell_id) or "all", "area_type": area_type}


def _hourly_ok(meta: dict) -> None:
    if meta.get("base_freq_seconds", 3600) > 3600:
        bad("these views need hourly or finer data")


@router.get("/datasets/{ds_id}/viz/heatmap")
def viz_heatmap(ds_id: str, cell_id: str | None = None, area_type: str | None = None, target: str | None = None):
    """Hour x weekday matrix of the mean target per cell per hourly slot. Scope: cell(s), an area_type, or all."""
    from ..data import viz
    meta = ready_meta(ds_id)
    _hourly_ok(meta)
    tgt = _target(meta, target)

    def build():
        cl, scope = _viz_scope(ds_id, cell_id, area_type)
        df = viz.hourly(ds_id, meta, [tgt], cl)
        if df.empty:
            bad("no data for this scope", 404)
        return clean({"target": tgt, "scope": scope, **viz.heatmap(df, tgt)})

    return result_cache.get((f"{ds_id}|viz_heat|{cell_id}|{area_type}|{tgt}", _stamp(meta)), build)


@router.get("/datasets/{ds_id}/viz/calendar")
def viz_calendar(ds_id: str, cell_id: str | None = None, area_type: str | None = None, target: str | None = None):
    """Daily mean target per cell over the whole period, with special_day / period labels and events per day."""
    from ..data import viz
    meta = ready_meta(ds_id)
    _hourly_ok(meta)
    tgt = _target(meta, target)

    def build():
        cl, scope = _viz_scope(ds_id, cell_id, area_type)
        cols = [tgt] + [c for c in ("special_day", "period") if c in meta.get("categorical_columns", [])]
        df = viz.hourly(ds_id, meta, cols, cl)
        if df.empty:
            bad("no data for this scope", 404)
        ev = loaders.load_ground_truth(ds_id, "events") if meta.get("ground_truth_dir") else None
        if ev is not None and cl:
            ev = ev[ev["cell_id"].isin(cl)]
        return clean({"target": tgt, "scope": scope, **viz.calendar_daily(df, tgt, ev)})

    return result_cache.get((f"{ds_id}|viz_cal|{cell_id}|{area_type}|{tgt}", _stamp(meta)), build)


@router.get("/datasets/{ds_id}/viz/cells")
def viz_cells(ds_id: str):
    """Per-cell map metrics: mean traffic, mean/p95/max load, average RSRP, missing share, plus static cell columns."""
    from ..data import viz
    meta = ready_meta(ds_id)
    return result_cache.get((f"{ds_id}|viz_cells", _stamp(meta)), lambda: clean(viz.cell_metrics(ds_id, meta)))


@router.get("/datasets/{ds_id}/viz/load")
def viz_load(ds_id: str):
    """load_pct distribution per area_type (box stats + histogram) and cells ranked by p95 load."""
    from ..data import viz
    meta = ready_meta(ds_id)
    return result_cache.get((f"{ds_id}|viz_load", _stamp(meta)), lambda: clean(viz.load_distribution(ds_id, meta)))


@router.get("/datasets/{ds_id}/viz/periods")
def viz_periods(ds_id: str, cell_id: str | None = None, area_type: str | None = None, target: str | None = None):
    """Mean hourly profile per period, special day (holiday/eid) and weekday/weekend."""
    from ..data import viz
    meta = ready_meta(ds_id)
    _hourly_ok(meta)
    tgt = _target(meta, target)

    def build():
        cl, scope = _viz_scope(ds_id, cell_id, area_type)
        cols = [tgt] + [c for c in ("special_day", "period") if c in meta.get("categorical_columns", [])]
        df = viz.hourly(ds_id, meta, cols, cl)
        if df.empty:
            bad("no data for this scope", 404)
        return clean({"target": tgt, "scope": scope, **viz.period_profiles(df, tgt)})

    return result_cache.get((f"{ds_id}|viz_periods|{cell_id}|{area_type}|{tgt}", _stamp(meta)), build)


@router.get("/datasets/{ds_id}/viz/weather")
def viz_weather(ds_id: str, cell_id: str | None = None, area_type: str | None = None, target: str | None = None):
    """Traffic relative to its typical level, binned by temperature (3 degC bins) and by rain intensity."""
    from ..data import viz
    meta = ready_meta(ds_id)
    _hourly_ok(meta)
    tgt = _target(meta, target)
    if not {"temperature_c", "precip_mm"} <= set(meta.get("numeric_columns", [])):
        bad("this dataset has no temperature_c / precip_mm columns", 404)

    def build():
        cl, scope = _viz_scope(ds_id, cell_id, area_type)
        df = viz.hourly(ds_id, meta, [tgt, "temperature_c", "precip_mm"], cl)
        if df.empty:
            bad("no data for this scope", 404)
        return clean({"target": tgt, "scope": scope, **viz.weather_impact(df, tgt)})

    return result_cache.get((f"{ds_id}|viz_weather|{cell_id}|{area_type}|{tgt}", _stamp(meta)), build)


@router.get("/datasets/{ds_id}/viz/mix")
def viz_mix(ds_id: str, refresh: bool = False):
    """Traffic by hour of day split by device_type and by service_type (sampled months of the raw table)."""
    from ..data import viz
    meta = ready_meta(ds_id)
    files = _raw_files(meta)
    if not files:
        bad("the device/service mix needs the raw device-level table, which this dataset does not have", 404)
    cache = loaders.dataset_dir(ds_id) / "viz_mix.json"
    if cache.exists() and not refresh:
        return json.loads(cache.read_text(encoding="utf-8"))
    res = clean(viz.mix(_pick_months(files)))
    cache.write_text(json.dumps(res), encoding="utf-8")
    return res


@router.get("/datasets/{ds_id}/viz/quality")
def viz_quality(ds_id: str):
    """Outages and anomalies from the ground truth, missing-slot share per cell and outage counts per day."""
    from ..data import viz
    meta = ready_meta(ds_id)
    return result_cache.get((f"{ds_id}|viz_quality", _stamp(meta)), lambda: clean(viz.quality(ds_id, meta)))
