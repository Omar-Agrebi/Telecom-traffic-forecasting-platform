"""KPI endpoint: contract and a few hand-checkable values on the tiny dataset."""
import numpy as np
import pytest
from fastapi.testclient import TestClient

from forecast_platform.core.config import settings
from tests.conftest import register_tiny_dataset


@pytest.fixture()
def client(tmp_storage, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path / "no_data")
    register_tiny_dataset("tiny")
    from forecast_platform.api import util
    from forecast_platform.api.app import create_app
    util.result_cache._d.clear()
    with TestClient(create_app()) as c:
        yield c


def test_kpis_contract(client):
    r = client.get("/api/datasets/tiny/kpis")
    assert r.status_code == 200, r.text
    k = r.json()
    for key in ("last7", "prev7", "all", "wow", "cells", "spark", "thresholds", "benchmark"):
        assert key in k
    last, prev, allw = k["last7"], k["prev7"], k["all"]
    assert last["n_cells"] == 3 and last["days"] == pytest.approx(7, abs=0.01)
    assert allw["traffic_mb"] == pytest.approx(allw["dl_mb"] + allw["ul_mb"], rel=1e-6)
    assert allw["traffic_mb"] >= last["traffic_mb"] > 0
    assert 0 <= last["busy_hour"] <= 23 and len(last["hourly_profile_mb"]) == 24
    assert last["busy_hour_share_pct"] > 100 / 24
    assert last["availability_pct"] == pytest.approx(100.0)
    assert k["wow"]["traffic_mb"] == pytest.approx(last["traffic_mb"] / prev["traffic_mb"] - 1)
    assert len(k["cells"]["busiest"]) == 3 and k["cells"]["busiest"][0]["cell_id"] == "C2"
    assert len(k["spark"]["dates"]) == len(k["spark"]["traffic_mb"]) <= 30
    assert k["benchmark"] is None
    assert np.isfinite(last["avg_rsrp_dbm"])


def test_kpis_cached_and_404(client):
    a = client.get("/api/datasets/tiny/kpis").json()
    b = client.get("/api/datasets/tiny/kpis").json()
    assert a == b
    assert client.get("/api/datasets/nope/kpis").status_code == 404
