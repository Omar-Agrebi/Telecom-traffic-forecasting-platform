import numpy as np
import pandas as pd
import pytest

from forecast_platform.data import upload
from tests.conftest import make_series


def test_series_upload_validation(tmp_storage, tmp_path):
    s = make_series(days=3)
    s = s.drop(index=[5, 6])           # gaps
    s.loc[10, "traffic_mb"] = -1.0     # negative
    s.loc[11, "traffic_mb"] = np.nan
    f = tmp_path / "s.csv"
    s.to_csv(f, index=False)
    meta = upload.stage_upload(f, "test")
    rep = upload.read_validation(meta["id"])
    assert rep["format"] == "series" and rep["ok"]
    assert rep["inferred_freq"] == "h" and rep["n_series"] == 3
    assert rep["gaps"] == 2 and rep["negative_values"]["traffic_mb"] == 1
    assert "traffic_mb" in rep["nan_share"]
    assert "temperature_c" in rep["covariates"]["forecastable"]
    assert "special_day" in rep["covariates"]["known_future"]
    assert "active_devices" in rep["covariates"]["past_only"]
    assert meta["status"] == "pending"
    assert upload.accept_upload(meta["id"])["status"] == "ready"
    stored = pd.read_parquet(tmp_storage / "datasets" / meta["id"] / "series.parquet")
    assert len(stored) == 3 * 72  # gaps re-inserted as NaN rows on the full grid


def test_duplicates_make_upload_invalid(tmp_storage, tmp_path):
    s = make_series(days=2)
    s = pd.concat([s, s.iloc[:3]])
    f = tmp_path / "d.parquet"
    s.to_parquet(f)
    meta = upload.stage_upload(f, "dup")
    assert meta["status"] == "invalid"
    assert any("duplicate" in e for e in upload.read_validation(meta["id"])["errors"])


def test_missing_columns_rejected(tmp_storage, tmp_path):
    f = tmp_path / "x.csv"
    pd.DataFrame({"a": [1]}).to_csv(f, index=False)
    with pytest.raises(upload.UploadError):
        upload.stage_upload(f, "x")


def test_size_limit(tmp_storage, tmp_path, monkeypatch):
    from forecast_platform.core.config import settings
    monkeypatch.setattr(settings, "upload_limit_mb", 0)
    f = tmp_path / "s.csv"
    make_series(days=1).to_csv(f, index=False)
    with pytest.raises(upload.UploadError, match="limit"):
        upload.stage_upload(f, "big")


def test_raw_format_is_aggregated():
    t = pd.Timestamp("2026-02-02 10:00")
    raw = pd.DataFrame({c: [None] * 3 for c in upload.RAW_COLUMNS})
    raw["timestamp"] = [t, t, t + pd.Timedelta("15min")]
    raw["session_id"] = ["S1", "S2", "S1"]
    raw["device_id"] = ["D1", "D2", "D1"]
    raw["cell_id"] = "100_1"
    raw["dl_mb"] = [1.0, 2.0, 3.0]
    raw["ul_mb"] = [0.5, 0.5, 0.5]
    raw["rsrp_dbm"] = [-90, -94, -92]
    raw["site_id"] = 100
    raw["band"], raw["bandwidth_mhz"], raw["capacity_mbps"] = "3", 20, 150
    raw["lat"], raw["lon"], raw["area_type"] = 36.8, 10.1, "urban"
    raw["zone_coverage"], raw["zone_dl_mbps"] = "4G", 30.0
    raw["local_event"] = ["none", "match", "none"]
    raw["temperature_c"], raw["precip_mm"] = 15.0, 0.0
    assert upload.detect_format(raw) == "raw"
    series, cells = upload.aggregate_raw(raw)
    a = series.set_index("timestamp").loc[t]
    assert a["traffic_mb"] == pytest.approx(4.0) and a["active_devices"] == 2
    assert a["avg_rsrp_dbm"] == pytest.approx(-92) and a["local_event"] == "match"
    assert len(series) == 96  # full day grid, empty slots = 0
    assert series["traffic_mb"].sum() == pytest.approx(7.5)
    assert cells.iloc[0]["capacity_mbps"] == 150
