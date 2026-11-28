"""Anomaly-detection lab: detectors on a synthetic weekly-seasonal series with injected spikes."""
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from forecast_platform.core.config import settings
from forecast_platform.evaluation import anomaly as an
from tests.conftest import register_tiny_dataset

SPIKES = [("C1", 1000, 2, 3.0), ("C2", 1400, 2, 2.5), ("C3", 1700, 1, 3.0), ("C0", 1850, 2, 3.0)]


@pytest.fixture(scope="module")
def ctx():
    rng = np.random.default_rng(0)
    ts = pd.date_range("2026-01-01", periods=24 * 7 * 12, freq="h")
    rows = []
    for i in range(5):
        base = 1000 * (1 + 0.5 * np.sin(2 * np.pi * (ts.hour.to_numpy() - 6) / 24)) * np.where(ts.day_of_week.to_numpy() >= 5, 0.8, 1.0)
        y = base * rng.lognormal(0, 0.08, len(ts))
        for c, a, n, f in SPIKES:
            if c == f"C{i}":
                y[a:a + n] *= f
        rows.append(pd.DataFrame({"timestamp": ts, "cell_id": f"C{i}", "traffic_mb": y, "special_day": "none", "period": "normal"}))
    df = pd.concat(rows, ignore_index=True)
    gt = pd.DataFrame([{"cell_id": c, "start": ts[a], "end": ts[a] + pd.Timedelta(hours=n), "factor": f} for c, a, n, f in SPIKES])
    out = pd.DataFrame({"cell_id": ["C4"], "start": [ts[500]], "end": [ts[503]]})
    df.loc[(df.cell_id == "C4") & (df.timestamp >= ts[500]) & (df.timestamp < ts[503]), "traffic_mb"] = np.nan
    ev = pd.DataFrame({"cell_id": [], "start": pd.to_datetime([]), "end": pd.to_datetime([]), "kind": []})
    return an.build_context(df, "traffic_mb", {"anomalies": gt, "outages": out, "events": ev}, iforest=True)


def test_runs_and_gap_fill():
    m = np.zeros((2, 10), dtype=bool)
    m[0, 2:4] = True
    m[0, 5] = True
    m[1, 9] = True
    c, a, b = an.runs(an._fill_gaps(m))
    assert list(zip(c, a, b)) == [(0, 2, 5), (1, 9, 9)]


@pytest.mark.parametrize("det", ["seasonal_z", "stl_like", "naive_ratio", "iforest"])
def test_detectors_find_spikes(ctx, det):
    thr = float(ctx.thr_grid[det][len(ctx.thr_grid[det]) // 2])
    r = an.evaluate(ctx, det, thr, an.WARMUP, ctx.L.shape[1], delay=True)
    assert r["n_truth"] == 4 and r["recall"] >= 0.75, r
    assert det == "iforest" or (r["precision"] is not None and r["precision"] > 0.3)


def test_threshold_monotone_and_summary(ctx):
    sw = an.sweep(ctx, "seasonal_z", an.WARMUP, ctx.L.shape[1])
    alerts = [r["n_alerts"] for r in sw]
    assert alerts == sorted(alerts, reverse=True)
    s = an.summary(ctx)
    assert set(s["detectors"]) == set(ctx.score) and s["detectors"]["seasonal_z"]["test"]["threshold"] == s["detectors"]["seasonal_z"]["threshold"]


def test_outage_detection(ctx):
    o = an.outage_eval(ctx)
    assert o["n_truth"] == 1 and o["missing_data"]["recall"] == 1.0 and o["missing_data"]["precision"] == 1.0


def test_detections_sorted(ctx):
    d = an.detections(ctx, "seasonal_z", 4.0)
    assert d and all(d[i]["score"] >= d[i + 1]["score"] for i in range(len(d) - 1))
    assert {x["label"] for x in d} <= {"TP", "FP", "explained"}


def test_api_requires_ground_truth(tmp_storage, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path / "no_data")
    register_tiny_dataset("tiny")
    from forecast_platform.api import util
    from forecast_platform.api.app import create_app
    util.result_cache._d.clear()
    with TestClient(create_app()) as c:
        r = c.get("/api/datasets/tiny/anomalies/summary")
        assert r.status_code == 404 and "ground-truth" in r.json()["detail"]


# --------------------------------------------------------------------------- volume per device

@pytest.fixture(scope="module")
def pd_ctx():
    """Hourly series with active_devices: C0 gets a volume-only x3 spike, C1 a x3 event where devices triple too."""
    rng = np.random.default_rng(1)
    ts = pd.date_range("2026-01-01", periods=24 * 7 * 8, freq="h")
    prof = 1 + 0.5 * np.sin(2 * np.pi * (ts.hour.to_numpy() - 6) / 24)
    rows = []
    for i in range(3):
        dev = 40 * prof * rng.lognormal(0, 0.1, len(ts))
        vol = dev * 25 * rng.lognormal(0, 0.1, len(ts))
        if i == 0:
            vol[1000:1002] *= 3.0           # injected anomaly: volume only
        if i == 1:
            vol[1000:1002] *= 3.0           # event: volume and devices together
            dev[1000:1002] *= 3.0
        rows.append(pd.DataFrame({"timestamp": ts, "cell_id": f"C{i}", "traffic_mb": vol, "active_devices": np.round(dev),
                                  "special_day": "none", "period": "normal"}))
    df = pd.concat(rows, ignore_index=True)
    gt = pd.DataFrame([{"cell_id": "C0", "start": ts[1000], "end": ts[1002], "factor": 3.0}])
    ev = pd.DataFrame([{"cell_id": "C1", "start": ts[1000], "end": ts[1002], "kind": "match"}])
    out = pd.DataFrame({"cell_id": [], "start": pd.to_datetime([]), "end": pd.to_datetime([])})
    return an.build_context(df.drop(columns="active_devices"), "traffic_mb", {"anomalies": gt, "outages": out, "events": ev},
                           iforest=False, fine=df)


def test_per_device_detectors_registered(pd_ctx):
    assert {"per_device_z", "combined"} <= set(pd_ctx.score)
    assert set(pd_ctx.score) <= set(an.DETECTORS)


def test_per_device_flags_volume_only_not_device_event(pd_ctx):
    z = pd_ctx.score["per_device_z"]
    assert np.nanmax(z[0, 1000:1002]) > 6.0          # volume without devices: large z
    assert np.nanmax(z[1, 1000:1002]) < 4.0          # devices rose with volume: per-device volume normal
    # the plain volume z sees both spikes, so the difference comes from the device normalisation
    assert np.nanmax(pd_ctx.score["seasonal_z"][1, 1000:1002]) > 4.5


def test_per_device_scored_and_combined_dominates(pd_ctx):
    r = an.evaluate(pd_ctx, "per_device_z", 5.0, an.WARMUP, pd_ctx.L.shape[1])
    assert r["recall"] == 1.0 and r["tp"] >= 1
    comb, a, b = pd_ctx.score["combined"], pd_ctx.score["per_device_z"], pd_ctx.score["seasonal_z"]
    m = np.isfinite(a) & np.isfinite(b)
    assert np.allclose(comb[m], np.maximum(a, b)[m])


def test_no_per_device_without_active_devices(ctx):
    assert "per_device_z" not in ctx.score
