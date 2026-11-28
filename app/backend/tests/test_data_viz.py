"""Data page visual endpoints, on the tiny dataset (3 cells, 21 hourly days)."""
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
    util.points_cache._d.clear()
    util.result_cache._d.clear()
    with TestClient(create_app()) as c:
        yield c


def test_heatmap_scopes(client):
    h = client.get("/api/datasets/tiny/viz/heatmap").json()
    assert len(h["matrix"]) == 7 and len(h["matrix"][0]) == 24 and h["n_cells"] == 3
    a = client.get("/api/datasets/tiny/viz/heatmap", params={"area_type": "urban"}).json()
    assert a["n_cells"] == 1
    c = client.get("/api/datasets/tiny/viz/heatmap", params={"cell_id": "C1"}).json()
    assert c["n_cells"] == 1 and c["matrix"][0][12] != a["matrix"][0][12]
    assert client.get("/api/datasets/tiny/viz/heatmap", params={"area_type": "campus"}).status_code == 404


def test_calendar(client):
    c = client.get("/api/datasets/tiny/viz/calendar").json()
    assert len(c["days"]) == 21 and c["days"][0]["date"] == "2026-02-01"
    assert c["days"][0]["period"] == "normal" and c["days"][0]["mb"] > 0


def test_cells_load_periods(client):
    cells = client.get("/api/datasets/tiny/viz/cells").json()["cells"]
    assert len(cells) == 3 and {"p95_load", "avg_rsrp", "missing_pct", "zone_coverage"} <= set(cells[0])
    assert cells[0]["p95_load"] >= cells[0]["mean_load"]
    ld = client.get("/api/datasets/tiny/viz/load").json()
    assert set(ld["areas"]) == {"urban", "suburban", "rural"} and len(ld["areas"]["urban"]["box"]) == 6
    assert ld["ranked"][0]["p95_load"] >= ld["ranked"][-1]["p95_load"]
    assert sum(ld["areas"]["urban"]["histogram"]) == ld["areas"]["urban"]["n"]
    p = client.get("/api/datasets/tiny/viz/periods").json()
    assert "normal" in p["profiles"] and len(p["profiles"]["normal"]["mean"]) == 24


def test_weather_quality_mix(client):
    w = client.get("/api/datasets/tiny/viz/weather").json()
    assert w["temperature"] and w["rain"][0]["label"] == "dry"
    q = client.get("/api/datasets/tiny/viz/quality").json()
    assert q["available"] is False and len(q["per_cell"]) == 3 and q["outages"] == []
    assert client.get("/api/datasets/tiny/viz/mix").status_code == 404
