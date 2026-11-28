import numpy as np
import pandas as pd
import pytest

from forecast_platform.data.resample import infer_freq_seconds, resample_series


def _slots():
    ts = pd.date_range("2026-03-20 00:00", periods=8, freq="15min")
    return pd.DataFrame({
        "timestamp": ts, "cell_id": "A",
        "traffic_mb": [1.0, 2, 3, 4, 5, np.nan, np.nan, np.nan],
        "active_devices": [1.0, 3, 2, 2, 1, 1, 1, 1],
        "avg_rsrp_dbm": [-90.0, -92, -94, -96, -90, -90, -90, -90],
        "load_pct": 0.0,
        "temperature_c": [10.0, 10, 10, 10, 12, 12, 12, 12],
        "precip_mm": [2.0, 2, 2, 2, 0, 0, 0, 0],   # mm per hour, repeated per slot
        "special_day": ["none", "eid", "holiday", "none"] * 2,
        "period": "ramadan",
        "local_event": ["none", "none", "match", "none"] * 2,
    })


def test_hourly_rules():
    out = resample_series(_slots(), "h", 900, capacity=pd.Series({"A": 150}))
    a, b = out.iloc[0], out.iloc[1]
    assert a["traffic_mb"] == pytest.approx(10.0)
    assert np.isnan(b["traffic_mb"])          # 3 of 4 slots missing -> NaN
    assert a["active_devices"] == 3           # max of slot counts (proxy)
    assert a["avg_rsrp_dbm"] == pytest.approx(-93.0)
    assert a["temperature_c"] == pytest.approx(10.0)
    assert a["precip_mm"] == pytest.approx(2.0)   # mm in the hour, not 4x
    assert a["special_day"] == "eid" and a["local_event"] == "match"
    assert a["load_pct"] == pytest.approx(10.0 * 8 / (150 * 3600))


def test_half_missing_is_scaled_not_nan():
    s = _slots()
    s.loc[2:3, "traffic_mb"] = np.nan  # 2 of 4 missing
    out = resample_series(s, "h", 900)
    assert out.iloc[0]["traffic_mb"] == pytest.approx(3.0 * 2)


def test_daily_precip_sum_and_freq_inference():
    s = _slots()
    assert infer_freq_seconds(s["timestamp"]) == 900
    out = resample_series(s, "D", 900)
    assert out.iloc[0]["precip_mm"] == pytest.approx(2.0)


def test_distinct_devices_override():
    dd = pd.DataFrame({"cell_id": ["A", "A"], "timestamp": pd.to_datetime(["2026-03-20 00:00", "2026-03-20 01:00"]),
                       "active_devices": [5.0, 1.0]})
    out = resample_series(_slots(), "h", 900, distinct_devices=dd)
    assert out.iloc[0]["active_devices"] == 5
