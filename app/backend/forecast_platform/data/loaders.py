"""Dataset registry and loaders.

A dataset lives in `storage/datasets/<id>/` with a `meta.json`. The built-in dataset points at
the generator output in `data/` (it is not copied); uploads are stored there as Parquet.
Every loader returns the series format: timestamp, cell_id, <numeric columns>, <categoricals>.
Another source (e.g. a real Orange feed) can be added as a new `kind` with its own reader.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from ..core.config import FREQS, settings
from .resample import freq_key_from_seconds, infer_freq_seconds, resample_series

BUILTIN_ID = "builtin"
STATIC_COLUMNS = ["site_id", "band", "bandwidth_mhz", "capacity_mbps", "lat", "lon",
                  "area_type", "zone_coverage", "zone_dl_mbps"]
STATIC_CATEGORICAL = ["area_type", "band", "zone_coverage"]
ID, TS = "cell_id", "timestamp"


class DatasetMissing(RuntimeError):
    pass


def dataset_dir(ds_id: str) -> Path:
    return settings.datasets_dir / ds_id


def file_hash(path: Path, chunk: int = 1 << 22) -> str:
    """sha256 of a file (first 64 MB + size + mtime for very large files, to stay fast)."""
    h = hashlib.sha256()
    p = Path(path)
    st = p.stat()
    h.update(f"{st.st_size}:{int(st.st_mtime)}".encode())
    with open(p, "rb") as f:
        read = 0
        while read < (64 << 20):
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
            read += len(b)
    return h.hexdigest()[:16]


# --------------------------------------------------------------------------- meta

def read_meta(ds_id: str) -> dict:
    p = dataset_dir(ds_id) / "meta.json"
    if not p.exists():
        raise KeyError(f"dataset not found: {ds_id}")
    return json.loads(p.read_text(encoding="utf-8"))


def write_meta(ds_id: str, meta: dict) -> None:
    d = dataset_dir(ds_id)
    d.mkdir(parents=True, exist_ok=True)
    (d / "meta.json").write_text(json.dumps(meta, indent=2, default=str), encoding="utf-8")


def list_datasets() -> list[dict]:
    if not settings.datasets_dir.exists():
        return []
    out = []
    for p in sorted(settings.datasets_dir.iterdir()):
        if (p / "meta.json").exists():
            out.append(json.loads((p / "meta.json").read_text(encoding="utf-8")))
    return out


def series_path(meta: dict) -> Path:
    return Path(meta["series_path"]) if meta.get("series_path") else dataset_dir(meta["id"]) / "series.parquet"


def summarize_series_file(path: Path) -> dict:
    """Cheap summary from Parquet metadata plus two small column reads."""
    pf = pq.ParquetFile(path)
    schema = pf.schema_arrow
    t = pq.read_table(path, columns=[TS, ID]).to_pandas()
    sec = infer_freq_seconds(t[TS].iloc[: min(len(t), 200_000)])
    import pyarrow as pa
    numeric, categorical = [], []
    for f in schema:
        if f.name in (TS, ID):
            continue
        ft = f.type
        is_num = (pa.types.is_integer(ft) or pa.types.is_floating(ft)) and not pa.types.is_dictionary(ft)
        (numeric if is_num else categorical).append(f.name)
    return {
        "n_rows": pf.metadata.num_rows,
        "n_series": int(t[ID].nunique()),
        "start": str(t[TS].min()),
        "end": str(t[TS].max()),
        "base_freq": freq_key_from_seconds(sec) or f"{sec}s",
        "base_freq_seconds": sec,
        "numeric_columns": numeric,
        "categorical_columns": categorical,
    }


def register_builtin(force: bool = False) -> dict:
    """Register `data/cell_view_all.parquet` as the built-in dataset (called at startup)."""
    src = settings.data_dir / "cell_view_all.parquet"
    if not src.exists():
        raise DatasetMissing(
            f"{src} does not exist. Run the dataset generator first: python generate.py --preset full")
    try:
        meta = read_meta(BUILTIN_ID)
        if not force and meta.get("source_hash") == file_hash(src):
            return meta
    except KeyError:
        pass
    summary = summarize_series_file(src)
    tgt = pd.read_parquet(src, columns=["traffic_mb"])["traffic_mb"]
    summary["missing_share"] = round(float(tgt.isna().mean()), 6)  # outage slots (NaN)
    raw_dir = settings.data_dir / "raw"
    meta = {
        "id": BUILTIN_ID,
        "name": "Generated Greater Tunis dataset",
        "kind": "builtin",
        "status": "ready",
        "series_path": str(src),
        "cells_path": str(settings.data_dir / "cells.csv"),
        "raw_glob": str(raw_dir / "dataset_*.parquet") if raw_dir.exists() else None,
        "ground_truth_dir": str(settings.data_dir / "ground_truth"),
        "source_hash": file_hash(src),
        "created": dt.datetime.now().isoformat(timespec="seconds"),
        "default_target": "traffic_mb",
        **summary,
    }
    write_meta(BUILTIN_ID, meta)
    return meta


# --------------------------------------------------------------------------- readers

def load_cells(ds_id: str) -> pd.DataFrame | None:
    meta = read_meta(ds_id)
    p = meta.get("cells_path")
    if not p:
        cand = dataset_dir(ds_id) / "cells.parquet"
        p = str(cand) if cand.exists() else None
    if not p or not Path(p).exists():
        return None
    cells = pd.read_csv(p) if str(p).endswith(".csv") else pd.read_parquet(p)
    cells[ID] = cells[ID].astype(str)
    keep = [ID] + [c for c in STATIC_COLUMNS if c in cells.columns]
    cells = cells[keep].copy()
    if "band" in cells.columns:
        cells["band"] = cells["band"].astype(str)
    if "capacity_mbps" not in cells.columns and {"bandwidth_mhz", "band"} <= set(cells.columns):
        f = np.where(cells["band"].astype(str) == "42", 5.5, 7.5)
        cells["capacity_mbps"] = np.floor(cells["bandwidth_mhz"] * f).astype(int)
    return cells.reset_index(drop=True)


def _base_series(meta: dict, columns: list[str] | None, cells: list[str] | None,
                 start=None, end=None) -> pd.DataFrame:
    path = series_path(meta)
    cols = None if columns is None else list(dict.fromkeys([TS, ID] + list(columns)))
    filters = []
    if cells:
        filters.append((ID, "in", list(cells)))
    if start is not None:
        filters.append((TS, ">=", pd.Timestamp(start)))
    if end is not None:
        filters.append((TS, "<=", pd.Timestamp(end)))
    df = pd.read_parquet(path, columns=cols, filters=filters or None)
    df[ID] = df[ID].astype(str).astype("category")
    df[TS] = pd.to_datetime(df[TS]).astype("datetime64[ns]")
    return df.sort_values([ID, TS]).reset_index(drop=True)


def distinct_devices(meta: dict, freq: str) -> pd.DataFrame | None:
    """Distinct device count per cell and period from the raw table (cached)."""
    glob = meta.get("raw_glob")
    if not glob:
        return None
    files = sorted(Path(glob).parent.glob(Path(glob).name))
    if not files:
        return None
    cache = dataset_dir(meta["id"]) / f"distinct_devices_{freq}.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    alias = FREQS[freq][0]
    parts = []
    for f in files:
        t = pd.read_parquet(f, columns=[TS, ID, "device_id"])
        t[TS] = t[TS].dt.floor(alias)
        t[ID] = t[ID].astype(str)
        parts.append(t.drop_duplicates().groupby([ID, TS], observed=True).size()
                     .rename("active_devices").reset_index())
        del t
    out = pd.concat(parts, ignore_index=True)
    # a period may straddle two monthly files only at day level for sessions crossing midnight
    out = out.groupby([ID, TS], as_index=False)["active_devices"].sum()
    out["active_devices"] = out["active_devices"].astype("float32")
    out.to_parquet(cache, index=False)
    return out


def load_series(ds_id: str, freq: str | None = None, columns: list[str] | None = None,
                cells: list[str] | None = None, start=None, end=None,
                use_raw_distinct: bool = True) -> pd.DataFrame:
    """Series at `freq` (default: the dataset's base frequency). Full-dataset resamples are cached."""
    meta = read_meta(ds_id)
    base = meta["base_freq"]
    freq = freq or base
    if freq == base:
        return _base_series(meta, columns, cells, start, end)
    cache = dataset_dir(ds_id) / f"series_{freq}.parquet"
    if not cache.exists():
        full = _base_series(meta, None, None)
        static = load_cells(ds_id)
        cap = static.set_index(ID)["capacity_mbps"] if static is not None and "capacity_mbps" in static else None
        dd = distinct_devices(meta, freq) if use_raw_distinct else None
        res = resample_series(full, freq, meta["base_freq_seconds"], capacity=cap, distinct_devices=dd)
        res.to_parquet(cache, index=False)
        meta.setdefault("resampled", {})[freq] = {
            "active_devices": "distinct count from raw" if dd is not None else "max of slot counts (proxy)"}
        write_meta(ds_id, meta)
        del full
    filters = []
    if cells:
        filters.append((ID, "in", list(cells)))
    if start is not None:
        filters.append((TS, ">=", pd.Timestamp(start)))
    if end is not None:
        filters.append((TS, "<=", pd.Timestamp(end)))
    cols = None if columns is None else list(dict.fromkeys([TS, ID] + list(columns)))
    df = pd.read_parquet(cache, columns=cols, filters=filters or None)
    df[ID] = df[ID].astype(str).astype("category")
    df[TS] = pd.to_datetime(df[TS]).astype("datetime64[ns]")
    return df.sort_values([ID, TS]).reset_index(drop=True)


def load_ground_truth(ds_id: str, name: str) -> pd.DataFrame | None:
    """outages / anomalies / events (built-in dataset only). Times parsed as datetimes."""
    meta = read_meta(ds_id)
    d = meta.get("ground_truth_dir")
    if not d:
        return None
    p = Path(d) / f"{name}.csv"
    if not p.exists():
        return None
    df = pd.read_csv(p)
    for c in ("start", "end"):
        if c in df.columns:
            df[c] = pd.to_datetime(df[c])
    df[ID] = df[ID].astype(str)
    return df


def delete_dataset(ds_id: str) -> None:
    if ds_id == BUILTIN_ID:
        raise ValueError("the built-in dataset cannot be deleted")
    shutil.rmtree(dataset_dir(ds_id), ignore_errors=True)
