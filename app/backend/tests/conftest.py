import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from forecast_platform.core.config import settings  # noqa: E402


@pytest.fixture()
def tmp_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "storage_dir", tmp_path / "storage")
    settings.ensure_dirs()
    return settings.storage_dir


def make_series(n_series=3, days=21, freq="h", seed=0, start="2026-02-01"):
    """Tiny synthetic cell_view-like table: daily + weekly pattern, noise, covariates."""
    rng = np.random.default_rng(seed)
    ts = pd.date_range(start, periods=days * (24 if freq == "h" else 96), freq=freq)
    rows = []
    for i in range(n_series):
        hour = ts.hour + ts.minute / 60
        daily = 1 + 0.8 * np.sin((hour - 6) / 24 * 2 * np.pi)
        weekly = np.where(ts.day_of_week >= 5, 1.2, 1.0)
        y = (100 + 30 * i) * daily * weekly * rng.lognormal(0, 0.1, len(ts))
        rows.append(pd.DataFrame({
            "timestamp": ts, "cell_id": f"C{i}", "traffic_mb": y, "dl_mb": y * 0.9, "ul_mb": y * 0.1,
            "active_devices": rng.poisson(20, len(ts)).astype("float32"),
            "avg_rsrp_dbm": (-90 + rng.normal(0, 1, len(ts))).astype("float32"),
            "load_pct": (y * 8 / (150 * 3600)).astype("float32"),
            "special_day": "none", "period": "normal", "local_event": "none",
            "temperature_c": (15 + 5 * np.sin(hour / 24 * 2 * np.pi)).astype("float32"),
            "precip_mm": np.zeros(len(ts), dtype="float32")}))
    df = pd.concat(rows, ignore_index=True)
    for c in ("special_day", "period", "local_event", "cell_id"):
        df[c] = df[c].astype("category")
    return df


def make_static(n_series=3):
    return pd.DataFrame({"cell_id": [f"C{i}" for i in range(n_series)],
                         "site_id": [1 + i for i in range(n_series)],
                         "band": (["3", "20", "42"] * n_series)[:n_series],
                         "bandwidth_mhz": 20, "capacity_mbps": 150, "lat": 36.8, "lon": 10.18,
                         "area_type": (["urban", "suburban", "rural"] * n_series)[:n_series],
                         "zone_coverage": "4G", "zone_dl_mbps": 30.0})


@pytest.fixture()
def tiny():
    return make_series(), make_static()


def register_tiny_dataset(ds_id="tiny", days=21, n_series=3):
    from forecast_platform.data import loaders
    d = loaders.dataset_dir(ds_id)
    d.mkdir(parents=True, exist_ok=True)
    make_series(n_series=n_series, days=days).to_parquet(d / "series.parquet", index=False)
    make_static(n_series).to_parquet(d / "cells.parquet", index=False)
    meta = {"id": ds_id, "name": ds_id, "kind": "upload", "status": "ready", "series_path": None,
            "cells_path": str(d / "cells.parquet"), "raw_glob": None, "ground_truth_dir": None,
            "default_target": "traffic_mb", **loaders.summarize_series_file(d / "series.parquet")}
    loaders.write_meta(ds_id, meta)
    return meta
