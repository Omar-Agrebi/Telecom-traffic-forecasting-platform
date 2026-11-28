"""Upload handling: format detection, validation report, raw -> series aggregation, storage."""
from __future__ import annotations

import datetime as dt
import uuid
from pathlib import Path

import numpy as np
import pandas as pd

from ..core.config import settings
from .calendar import load_calendar
from .loaders import ID, STATIC_COLUMNS, TS, dataset_dir, write_meta
from .resample import freq_key_from_seconds, infer_freq_seconds

RAW_COLUMNS = [
    "timestamp", "session_id", "device_id", "device_type", "session_start", "session_end",
    "service_type", "dl_mb", "ul_mb", "active_sec", "avg_rate_mbps", "rsrp_dbm", "site_id",
    "cell_id", "band", "bandwidth_mhz", "capacity_mbps", "lat", "lon", "area_type",
    "zone_coverage", "zone_dl_mbps", "special_day", "period", "local_event",
    "temperature_c", "precip_mm"]
RAW_KEY_COLUMNS = {"timestamp", "session_id", "device_id", "cell_id", "dl_mb", "ul_mb"}
KNOWN_FUTURE = {"special_day", "period", "local_event"}
FORECASTABLE = {"temperature_c", "precip_mm"}


class UploadError(ValueError):
    pass


def read_table(path: Path) -> pd.DataFrame:
    p = str(path).lower()
    if p.endswith(".parquet") or p.endswith(".pq"):
        return pd.read_parquet(path)
    if p.endswith(".csv") or p.endswith(".csv.gz") or p.endswith(".txt"):
        return pd.read_csv(path)
    raise UploadError("unsupported file type: use .csv or .parquet")


def detect_format(df: pd.DataFrame) -> str:
    cols = set(df.columns)
    if RAW_KEY_COLUMNS <= cols:
        return "raw"
    if {TS, ID} <= cols:
        return "series"
    missing = {TS, ID} - cols
    raise UploadError(f"cannot detect the format: missing required column(s) {sorted(missing)}")


def aggregate_raw(raw: pd.DataFrame, freq_seconds: int = 900) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Raw 27-column table -> (cell_view series, cells static table), README section 4.3 rules.

    Empty slots get 0 traffic; outages cannot be told apart from empty slots in an upload, so
    they also get 0 (documented in the validation report).
    """
    raw = raw.copy()
    raw[TS] = pd.to_datetime(raw[TS])
    raw[ID] = raw[ID].astype(str)
    alias = f"{freq_seconds}s"
    raw[TS] = raw[TS].dt.floor(alias)
    cells = (raw.groupby(ID, observed=True)[[c for c in STATIC_COLUMNS if c in raw.columns]]
             .first().reset_index())
    g = raw.groupby([ID, TS], observed=True)
    agg = pd.DataFrame({
        "dl_mb": g["dl_mb"].sum(),
        "ul_mb": g["ul_mb"].sum(),
        "active_devices": g["device_id"].nunique().astype("float32"),
    })
    if "rsrp_dbm" in raw.columns:
        agg["avg_rsrp_dbm"] = g["rsrp_dbm"].mean().astype("float32")
    for c in ("local_event",):
        if c in raw.columns:
            agg[c] = g[c].agg(lambda s: next((v for v in s if v != "none"), "none"))
    agg = agg.reset_index()
    grid_ts = pd.date_range(raw[TS].min().normalize(), raw[TS].max().normalize() + pd.Timedelta("1D"),
                            freq=alias, inclusive="left")
    grid = pd.MultiIndex.from_product([sorted(raw[ID].unique()), grid_ts], names=[ID, TS]).to_frame(index=False)
    out = grid.merge(agg, on=[ID, TS], how="left")
    out[["dl_mb", "ul_mb", "active_devices"]] = out[["dl_mb", "ul_mb", "active_devices"]].fillna(0)
    out["traffic_mb"] = out["dl_mb"] + out["ul_mb"]
    if "avg_rsrp_dbm" in out.columns:
        base = out.groupby(ID)["avg_rsrp_dbm"].transform("mean")
        out["avg_rsrp_dbm"] = out["avg_rsrp_dbm"].fillna(base).astype("float32")
    if "capacity_mbps" in cells.columns:
        cap = out[ID].map(cells.set_index(ID)["capacity_mbps"]).astype(float)
        out["load_pct"] = (out["traffic_mb"] * 8 / (cap * freq_seconds)).astype("float32")
    cal = load_calendar()
    out["special_day"] = pd.Categorical(cal.special_day(out[TS]))
    out["period"] = pd.Categorical(cal.period(out[TS]))
    out["local_event"] = out.get("local_event", pd.Series("none", index=out.index)).fillna("none").astype("category")
    for c in ("temperature_c", "precip_mm"):
        if c in raw.columns:
            hourly = raw.assign(_h=raw[TS].dt.floor("h")).groupby([ID, "_h"])[c].mean()
            key = pd.MultiIndex.from_arrays([out[ID], out[TS].dt.floor("h")])
            vals = pd.Series(hourly.reindex(key).to_numpy(), index=out.index)
            out[c] = vals.groupby(out[ID]).transform(lambda s: s.ffill().bfill()).astype("float32")
    order = [TS, ID, "traffic_mb", "dl_mb", "ul_mb", "active_devices", "avg_rsrp_dbm", "load_pct",
             "special_day", "period", "local_event", "temperature_c", "precip_mm"]
    return out[[c for c in order if c in out.columns]], cells


def validate_series(df: pd.DataFrame, fmt: str, notes: list[str] | None = None) -> dict:
    """Validation report shown before an upload is accepted."""
    notes = list(notes or [])
    errors: list[str] = []
    try:
        ts = pd.to_datetime(df[TS])
    except Exception as e:  # noqa: BLE001
        raise UploadError(f"timestamp column cannot be parsed as dates: {e}") from e
    df = df.assign(**{TS: ts, ID: df[ID].astype(str)})
    sec = infer_freq_seconds(ts)
    freq = freq_key_from_seconds(sec)
    if freq is None:
        errors.append(f"inferred spacing {sec}s is not one of 15 min, hourly or daily")
    numeric = [c for c in df.columns if c not in (TS, ID) and pd.api.types.is_numeric_dtype(df[c])]
    other = [c for c in df.columns if c not in (TS, ID) and c not in numeric]
    if not numeric:
        errors.append("no numeric column that could be a target")
    dup = int(df.duplicated([ID, TS]).sum())
    if dup:
        errors.append(f"{dup} duplicate (cell_id, timestamp) rows")
    n_series = int(df[ID].nunique())
    span = pd.date_range(ts.min(), ts.max(), freq=f"{sec}s") if sec else pd.DatetimeIndex([])
    expected = len(span) * n_series
    gaps = max(expected - (len(df) - dup), 0)
    nan_share = {c: round(float(df[c].isna().mean()), 5) for c in df.columns if df[c].isna().any()}
    negatives = {c: int((df[c] < 0).sum()) for c in numeric
                 if c not in ("avg_rsrp_dbm", "temperature_c", "rsrp_dbm") and (df[c] < 0).any()}
    # covariate classes
    per_series_const = [c for c in df.columns if c not in (TS, ID)
                        and (c in STATIC_COLUMNS or c not in numeric)
                        and df.groupby(ID, observed=True)[c].nunique(dropna=False).max() <= 1]
    classes = {
        "known_future": sorted(c for c in df.columns if c in KNOWN_FUTURE) + ["hour", "weekday", "weekend (derived)"],
        "forecastable": sorted(c for c in df.columns if c in FORECASTABLE),
        "past_only": sorted(c for c in numeric if c not in FORECASTABLE and c not in per_series_const),
        "static": sorted(per_series_const),
    }
    target_candidates = [c for c in numeric if c not in FORECASTABLE and c not in per_series_const]
    default_target = "traffic_mb" if "traffic_mb" in numeric else (target_candidates[0] if target_candidates else None)
    classes["past_only"] = [c for c in classes["past_only"] if c != default_target]
    return {
        "format": fmt,
        "ok": not errors,
        "errors": errors,
        "notes": notes,
        "columns": [{"name": c, "dtype": str(df[c].dtype)} for c in df.columns],
        "inferred_freq": freq or f"{sec}s",
        "freq_seconds": sec,
        "start": str(ts.min()),
        "end": str(ts.max()),
        "n_series": n_series,
        "n_rows": int(len(df)),
        "duplicates": dup,
        "gaps": int(gaps),
        "gap_share": round(gaps / expected, 5) if expected else 0.0,
        "nan_share": nan_share,
        "negative_values": negatives,
        "covariates": classes,
        "target_candidates": target_candidates,
        "default_target": default_target,
        "other_columns": other,
    }


def complete_grid(df: pd.DataFrame, sec: int) -> pd.DataFrame:
    """Reindex to a full (cell x slot) grid; absent slots become NaN (missing data)."""
    ts = pd.date_range(df[TS].min(), df[TS].max(), freq=f"{sec}s")
    idx = pd.MultiIndex.from_product([sorted(df[ID].astype(str).unique()), ts], names=[ID, TS])
    out = df.assign(**{ID: df[ID].astype(str)}).set_index([ID, TS]).reindex(idx).reset_index()
    return out[[TS, ID] + [c for c in df.columns if c not in (TS, ID)]]


def stage_upload(file_path: Path, name: str, cells_file: Path | None = None) -> dict:
    """Read, validate and store an upload as a *pending* dataset. Returns its meta."""
    size_mb = Path(file_path).stat().st_size / 1e6
    if size_mb > settings.upload_limit_mb:
        raise UploadError(f"file is {size_mb:.0f} MB; the limit is {settings.upload_limit_mb} MB")
    df = read_table(file_path)
    fmt = detect_format(df)
    notes = []
    cells = None
    if fmt == "raw":
        missing = [c for c in RAW_COLUMNS if c not in df.columns]
        if missing:
            notes.append(f"raw format without {missing}: those parts of the aggregation are skipped")
        df, cells = aggregate_raw(df)
        notes.append("raw data aggregated to cell_view rules (README section 4.3); empty slots = 0, "
                     "outages cannot be detected in an upload")
    report = validate_series(df, fmt, notes)
    ds_id = "up_" + uuid.uuid4().hex[:10]
    d = dataset_dir(ds_id)
    d.mkdir(parents=True, exist_ok=True)
    if report["ok"]:
        df = df.assign(**{TS: pd.to_datetime(df[TS])})
        df = complete_grid(df, report["freq_seconds"]) if report["gaps"] else df
        for c in df.columns:
            if df[c].dtype == object and c != ID:
                df[c] = df[c].astype("category")
        df[ID] = df[ID].astype(str)
        df.sort_values([ID, TS]).to_parquet(d / "series.parquet", index=False)
    if cells_file is not None:
        c = read_table(cells_file)
        if ID not in c.columns:
            report["errors"].append("cells file has no cell_id column")
            report["ok"] = False
        else:
            cells = c
    if cells is not None:
        cells[ID] = cells[ID].astype(str)
        if "band" in cells.columns:
            cells["band"] = cells["band"].astype(str)
        cells.to_parquet(d / "cells.parquet", index=False)
    meta = {
        "id": ds_id, "name": name, "kind": "upload", "status": "pending" if report["ok"] else "invalid",
        "series_path": None, "cells_path": str(d / "cells.parquet") if cells is not None else None,
        "raw_glob": None, "ground_truth_dir": None,
        "created": dt.datetime.now().isoformat(timespec="seconds"),
        "default_target": report["default_target"],
        "n_rows": report["n_rows"], "n_series": report["n_series"], "start": report["start"],
        "end": report["end"], "base_freq": report["inferred_freq"], "base_freq_seconds": report["freq_seconds"],
        "numeric_columns": [c["name"] for c in report["columns"]
                            if c["name"] not in (TS, ID) and c["name"] not in report["other_columns"]],
        "categorical_columns": report["other_columns"],
        "upload_format": fmt,
    }
    write_meta(ds_id, meta)
    import json
    (d / "validation.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    return meta


def accept_upload(ds_id: str) -> dict:
    from .loaders import read_meta
    meta = read_meta(ds_id)
    if meta["status"] != "pending":
        raise UploadError(f"dataset {ds_id} is {meta['status']}, it cannot be accepted")
    meta["status"] = "ready"
    write_meta(ds_id, meta)
    return meta


def read_validation(ds_id: str) -> dict:
    import json
    p = dataset_dir(ds_id) / "validation.json"
    if not p.exists():
        from .loaders import read_meta
        m = read_meta(ds_id)
        return {"format": "builtin", "ok": True, "notes": ["built-in dataset, validated by validate.py "
                                                           "(reports/report_full.md); NaN slots are injected outages"],
                "inferred_freq": m.get("base_freq"), "start": m.get("start"), "end": m.get("end"),
                "n_series": m.get("n_series"), "n_rows": m.get("n_rows"), "duplicates": 0, "gaps": 0,
                "missing_share": m.get("missing_share"),
                "nan_share": {"traffic_mb": m.get("missing_share")} if m.get("missing_share") else {}}
    return json.loads(p.read_text(encoding="utf-8"))
