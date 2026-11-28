"""Shared helpers for the API: JSON conversion, caches, error helpers."""
from __future__ import annotations

import json
import threading
from collections import OrderedDict
from pathlib import Path

import numpy as np
import pandas as pd
from fastapi import HTTPException

from ..data import loaders


def records(df: pd.DataFrame) -> list[dict]:
    """DataFrame -> list of JSON-safe dicts (NaN -> null, timestamps ISO)."""
    if df is None or len(df) == 0:
        return []
    return json.loads(df.to_json(orient="records", date_format="iso", double_precision=6))


def clean(o):
    """Recursively make python/numpy values JSON-safe (NaN/inf -> None)."""
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, (np.floating, float)):
        return None if not np.isfinite(o) else float(o)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, (pd.Timestamp,)):
        return o.isoformat()
    return o


def col_values(s: pd.Series) -> list:
    if pd.api.types.is_datetime64_any_dtype(s):
        return s.dt.strftime("%Y-%m-%dT%H:%M:%S").tolist()
    if pd.api.types.is_numeric_dtype(s):
        a = s.to_numpy(dtype=float, na_value=np.nan)
        out = np.round(a, 4).astype(object)
        out[~np.isfinite(a)] = None
        return out.tolist()
    return s.astype(object).where(s.notna(), None).tolist()


class LRU:
    """Tiny thread-safe LRU keyed by (key, mtime) so a changed file is reloaded."""

    def __init__(self, size: int = 4):
        self.size, self._d, self._lock = size, OrderedDict(), threading.Lock()

    def get(self, key, loader):
        with self._lock:
            if key in self._d:
                self._d.move_to_end(key)
                return self._d[key]
        val = loader()
        with self._lock:
            self._d[key] = val
            self._d.move_to_end(key)
            while len(self._d) > self.size:
                self._d.popitem(last=False)
        return val

    def drop_prefix(self, prefix: str) -> None:
        with self._lock:
            for k in [k for k in self._d if str(k[0]).startswith(prefix)]:
                del self._d[k]


points_cache = LRU(4)
result_cache = LRU(64)


def read_points(path: Path) -> pd.DataFrame:
    """forecasts.parquet, cached in memory (LRU of 4 experiments)."""
    key = (str(path), path.stat().st_mtime_ns)
    return points_cache.get(key, lambda: pd.read_parquet(path))


def bad(msg: str, code: int = 400):
    raise HTTPException(status_code=code, detail=msg)


def dataset_meta(ds_id: str) -> dict:
    try:
        return loaders.read_meta(ds_id)
    except KeyError:
        raise HTTPException(404, f"dataset not found: {ds_id}") from None


def ready_meta(ds_id: str) -> dict:
    m = dataset_meta(ds_id)
    if m.get("status") != "ready":
        bad(f"dataset {ds_id} is {m.get('status')}, not ready (accept the upload first)", 409)
    return m


def split_csv(v: str | list[str] | None) -> list[str] | None:
    if v is None:
        return None
    items = v if isinstance(v, list) else [v]
    out = [p.strip() for x in items for p in str(x).split(",") if p.strip()]
    return out or None
