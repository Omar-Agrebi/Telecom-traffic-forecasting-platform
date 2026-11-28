"""Capacity planning: trend recovery, exhaustion months, scenarios, recommendation rules, API contract."""
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from forecast_platform.core.config import settings
from forecast_platform.forecasting import capacity as cap
from tests.conftest import register_tiny_dataset

GROWTH = 0.03          # +3% per month
WEEKS = 26


def make_growing(n_weeks=WEEKS, growth=GROWTH, levels=(0.2, 0.5, 0.7), seed=1):
    """Hourly loads with a daily cycle, a monthly growth trend and noise; busy-hour p95 ~ level."""
    rng = np.random.default_rng(seed)
    ts = pd.date_range("2026-01-05", periods=n_weeks * 7 * 24, freq="h")   # a Monday
    months = (ts - ts[0]).days.to_numpy() / cap.MONTH_DAYS
    hour = ts.hour.to_numpy()
    daily = 0.55 + 0.45 * np.sin((hour - 9) / 24 * 2 * np.pi)              # 0.1 .. 1.0
    rows = []
    for i, lv in enumerate(levels):
        load = lv * daily * (1 + growth) ** months * rng.lognormal(0, 0.03, len(ts))
        rows.append(pd.DataFrame({"timestamp": ts, "cell_id": f"C{i}", "load_pct": load.astype("float32"),
                                  "traffic_mb": load * 150 * 3600 / 8, "period": "normal", "special_day": "none"}))
    h = pd.concat(rows, ignore_index=True)
    static = pd.DataFrame({"cell_id": [f"C{i}" for i in range(len(levels))], "site_id": [1, 1, 2],
                           "band": ["3", "20", "42"], "bandwidth_mhz": 20,
                           "capacity_mbps": [150, 150, 110], "area_type": ["urban", "urban", "rural"],
                           "lat": 36.8, "lon": 10.18})
    return h, static


@pytest.fixture(scope="module")
def fit():
    h, static = make_growing()
    return cap.fit_capacity(h, static, 3600)


def test_trend_recovered(fit):
    g = np.expm1(fit.slope)
    assert np.allclose(g, GROWTH, atol=0.004)
    assert np.all(fit.slope_lo <= fit.slope) and np.all(fit.slope <= fit.slope_hi)
    assert fit.n_weeks == WEEKS and fit.regressors == []


def test_months_to_threshold_matches_closed_form(fit):
    thr = 0.9
    p = cap.project(fit, thr, 24)
    expect = np.log(thr / np.exp(fit.level)) / fit.slope        # trend-only crossing
    assert np.allclose(p.months_trend, np.maximum(expect, 0))
    for j in range(3):
        if p.now[j] >= thr:
            assert p.months[j] == 0
        elif expect[j] <= 23:
            assert p.months[j] == pytest.approx(expect[j], abs=0.3)  # weekly grid
            assert p.earliest[j] <= p.months[j] <= (p.latest[j] if np.isfinite(p.latest[j]) else 99)
    # the low-load cell (0.2 -> ~0.27) does not reach 90% in 24 months at +3%/month
    assert np.isnan(p.months[0])
    assert np.all(p.p10 <= p.p50 + 1e-12) and np.all(p.p50 <= p.p90 + 1e-12)


def test_scenario_factor_and_growth(fit):
    base = cap.project(fit, 0.8, 12)
    double = cap.project(fit, 0.8, 12, factor=2.0)
    assert np.allclose(double.p50, 2 * base.p50) and np.allclose(double.now, 2 * base.now)
    grown = cap.project(fit, 0.8, 12, extra_growth_year=0.2)
    assert grown.p50[0, -1] / base.p50[0, -1] == pytest.approx(1.2 ** (base.dt[-1] / 12), rel=1e-6)
    sc = cap.Scenario(subscriber_weight=3, weather_uplift_pct=10, event_uplift_pct=50, event_cells=["C1"])
    assert np.allclose(cap.demand_factor(fit, sc), [3.3, 4.95, 3.3])


def test_recommendation_rules():
    cells = pd.DataFrame({"cell_id": ["A", "B", "C", "D", "E"], "site_id": [1, 1, 2, 3, 4],
                          "band": ["3", "20", "3", "42", "20"], "capacity_mbps": [150, 150, 75, 110, 150],
                          "area_type": ["urban", "urban", "suburban", "urban", "rural"]})
    peak = np.array([0.9, 0.3, 1.2, 2.0, 2.5])
    recs = {r["cell_id"]: r for r in cap.recommend(cells, peak, np.array([3, np.nan, 0, 0, 0]), 0.8, 12)}
    assert recs["B"]["action"] == "ok"
    assert recs["A"]["action"] == "steering"            # 15 Mbps excess, co-sited B has 75 Mbps spare
    assert recs["C"]["action"] == "carrier" and "10 MHz" in recs["C"]["detail"]   # 75 -> 150 Mbps fixes 1.2
    assert recs["D"]["action"] == "small_cell"          # needs 275 Mbps: +110 per small cell -> 2 cells
    assert "deploy 2 band 42" in recs["D"]["detail"]
    assert recs["E"]["action"] == "carrier" and "low-band" in recs["E"]["detail"]  # rural: carriers, no small cells
    assert recs["D"]["required_capacity_mbps"] == pytest.approx(2.0 * 110 / 0.8)


def test_histogram():
    assert cap.histogram(np.array([0.01, 0.06, 0.07, 5.0, np.nan]), 0.05, 0.2) == [1, 2, 0, 0, 1]


# --------------------------------------------------------------------------- API

@pytest.fixture()
def client(tmp_storage, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path / "no_data")
    from forecast_platform.data import loaders
    h, static = make_growing()
    d = loaders.dataset_dir("grow")
    d.mkdir(parents=True, exist_ok=True)
    h.to_parquet(d / "series.parquet", index=False)
    static.to_parquet(d / "cells.parquet", index=False)
    meta = {"id": "grow", "name": "grow", "kind": "upload", "status": "ready", "series_path": None,
            "cells_path": str(d / "cells.parquet"), "raw_glob": None, "ground_truth_dir": None,
            "default_target": "traffic_mb", **loaders.summarize_series_file(d / "series.parquet")}
    loaders.write_meta("grow", meta)
    register_tiny_dataset("tiny")          # only 3 weeks: too short
    from forecast_platform.api import util
    from forecast_platform.api.app import create_app
    util.result_cache._d.clear()
    with TestClient(create_app()) as c:
        yield c


def test_capacity_endpoint(client):
    r = client.get("/api/datasets/grow/capacity", params={"threshold": 0.9, "horizon_months": 24})
    assert r.status_code == 200, r.text
    k = r.json()
    assert k["history"]["n_weeks"] == WEEKS and len(k["cells"]) == 3
    assert k["kpis"]["n_cells"] == 3 and k["kpis"]["worst_cell"]["cell_id"] == "C2"
    first = k["cells"][0]
    assert first["cell_id"] == "C2" and first["growth_pct_month"] == pytest.approx(3, abs=0.4)
    assert {a["area_type"] for a in k["areas"]} == {"urban", "rural"}
    assert k["kpis"]["cells_at_risk_12m"] >= 1

    c = client.get("/api/datasets/grow/capacity/cells/C2", params={"threshold": 0.9, "factor": 2})
    assert c.status_code == 200, c.text
    cj = c.json()
    assert len(cj["history"]["week"]) == WEEKS and len(cj["projection"]["p50"]) == len(cj["projection"]["week"])
    assert cj["months_to_threshold"] == 0         # doubled demand is already above 90%
    assert client.get("/api/datasets/grow/capacity/cells/NOPE").status_code == 404


def test_scenario_endpoint(client):
    r = client.post("/api/datasets/grow/capacity/scenario", json={})
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["summary"]["base"] == s["summary"]["scenario"]
    assert len(s["cells"]) == 3 and sum(s["actions"].values()) == 3
    assert sum(s["distribution"]["base_now"]) == 3

    body = {"subscriber_weight": 2, "extra_bandwidth_mhz": 20, "upgrade_mode": "selected", "upgrade_cells": ["C0"],
            "event_cells": ["ZZ"], "event_uplift_pct": 30}
    s2 = client.post("/api/datasets/grow/capacity/scenario", json=body).json()
    assert s2["unknown_cells"] == ["ZZ"]
    c0 = next(c for c in s2["cells"] if c["cell_id"] == "C0")
    assert c0["upgraded"] and c0["capacity_after_mbps"] == pytest.approx(150 + 20 * 7.5)
    assert c0["factor"] == pytest.approx(2 * 150 / 300)
    assert s2["summary"]["scenario"]["cells_over_now"] >= s["summary"]["scenario"]["cells_over_now"]
    assert s2["summary"]["cells_needing_upgrade"] == sum(c["action"] != "ok" for c in s2["cells"])

    assert client.post("/api/datasets/grow/capacity/scenario", json={"upgrade_mode": "x"}).status_code == 422
    assert client.post("/api/datasets/grow/capacity/scenario", json={"bogus": 1}).status_code == 422


def test_too_short_history(client):
    r = client.get("/api/datasets/tiny/capacity")
    assert r.status_code == 400 and "weeks" in r.json()["detail"]
