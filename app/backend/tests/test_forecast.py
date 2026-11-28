import json

import numpy as np
import pandas as pd
import pytest

from forecast_platform.forecasting.alerts import compute_alerts, prob_exceed, to_load
from forecast_platform.forecasting.forecast import ForecastConfig, run_forecast
from tests.conftest import register_tiny_dataset


def test_prob_exceed_matches_quantiles():
    p10, p50, p90 = np.array([0.5]), np.array([0.7]), np.array([1.0])
    assert prob_exceed(p10, p50, p90, 1.0)[0] == pytest.approx(0.1)
    assert prob_exceed(p10, p50, p90, 0.7)[0] == pytest.approx(0.5)
    assert prob_exceed(p10, p50, p90, 0.5)[0] == pytest.approx(0.9)
    assert prob_exceed(p10, p50, p90, 2.0)[0] < 0.01


def test_alerts_first_crossing_and_peak():
    ds = pd.date_range("2026-11-01", periods=4, freq="h")
    fc = pd.DataFrame({"unique_id": "A", "ds": ds, "p10": [10, 10, 10, 10.0], "p50": [20, 50, 60, 20.0],
                       "p90": [30, 70, 90, 30.0]})
    fc = to_load(fc, pd.Series({"A": 1.0 / 3600 * 8 * 100}), 3600, "traffic_mb")  # capacity so load = mb / 100
    alerts, _ = compute_alerts(fc, 0.8)
    a = alerts.iloc[0]
    assert a["alert"] and a["first_crossing"] == str(ds[2])
    assert a["peak_load_p90"] == pytest.approx(0.9) and a["hours_over"] == 1


def test_forecast_mode_on_tiny_dataset(tmp_storage):
    register_tiny_dataset()
    out = tmp_storage / "fc"
    s = run_forecast(ForecastConfig(dataset_id="tiny", model="seasonal_naive", horizon=24, threshold=0.0001), out)
    fc = pd.read_parquet(out / "forecast.parquet")
    assert len(fc) == 3 * 24 and (fc.p10 <= fc.p50).all() and (fc.p50 <= fc.p90).all()
    assert fc["ds"].min() > pd.Timestamp("2026-02-21 23:00") - pd.Timedelta(hours=1)
    al = pd.read_csv(out / "alerts.csv")
    assert len(al) == 3 and al["alert"].all() and s["n_alerts"] == 3
    assert "weather" in s["weather_source"] or "seasonal" in s["weather_source"]
    assert json.loads((out / "config.json").read_text())["forecast"]["model"] == "seasonal_naive"


def test_forecast_html_export(tmp_storage, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from forecast_platform import worker
    from forecast_platform.api.app import create_app
    from forecast_platform.core.config import settings

    monkeypatch.setattr(settings, "data_dir", tmp_path / "no_data")
    register_tiny_dataset("tiny")
    with TestClient(create_app()) as c:
        r = c.post("/api/forecasts", json={"dataset_id": "tiny", "model": "seasonal_naive", "horizon": 24,
                                           "threshold_pct": 0.0001, "weather": "simulated"})
        assert r.status_code == 201, r.text
        fid = r.json()["id"]
        assert c.get(f"/api/forecasts/{fid}/export", params={"format": "html"}).status_code == 404  # not finished yet
        worker.process_queue()
        r = c.get(f"/api/forecasts/{fid}/export", params={"format": "html"})
        assert r.status_code == 200 and "text/html" in r.headers["content-type"]
        assert "data:image/png;base64" in r.text and "critical" in r.text or "warning" in r.text
        assert c.get("/api/forecasts/nope/export", params={"format": "html"}).status_code == 404
