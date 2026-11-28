"""Explainability artefacts of the tree models: backtest capture, API payload, post-hoc refit."""
import json
import shutil

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from forecast_platform.core.config import settings
from forecast_platform.evaluation import explain as X
from tests.conftest import register_tiny_dataset

pytest.importorskip("mlforecast")
pytest.importorskip("lightgbm")

EXP = {"dataset_id": "tiny", "models": ["seasonal_naive", "lightgbm"], "train_start": "2026-02-01",
       "eval_start": "2026-02-15", "eval_end": "2026-02-18", "refit_every": 48, "preset": "fast",
       "model_params": {"lightgbm": {"n_estimators": 30, "n_windows": 2}},
       "covariates": {"use": True, "study": True}, "name": "explain"}


def test_feature_groups():
    assert X.feature_group("lag24") == "target_lags"
    assert X.feature_group("rolling_mean_lag1_window_size24") == "rolling"
    assert X.feature_group("seasonal_rolling_mean_lag24_season_length24_window_size7") == "rolling"
    assert X.feature_group("hour") == "calendar" and X.feature_group("is_weekend") == "calendar"
    assert X.feature_group("special_day") == "special_days" and X.feature_group("local_event") == "special_days"
    assert X.feature_group("temperature_c") == "weather" and X.feature_group("precip_mm") == "weather"
    assert X.feature_group("active_devices_lag24") == "past_covariates"
    assert X.feature_group("area_type") == "static" and X.feature_group("capacity_mbps") == "static"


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


@pytest.fixture()
def exp_id(client):
    from forecast_platform import worker
    r = client.post("/api/experiments", json=EXP)
    assert r.status_code == 201, r.text
    assert worker.process_queue() == 1
    eid = r.json()["id"]
    assert client.get(f"/api/experiments/{eid}").json()["status"] == "done"
    return eid


def test_backtest_writes_artifacts_and_endpoint(client, exp_id):
    d = settings.experiments_dir / exp_id / X.DIRNAME
    doc = json.loads((d / X.SUMMARY).read_text(encoding="utf-8"))
    assert doc["version"] == X.VERSION and doc["source"] == "backtest"
    assert set(doc["models"]) == {"lightgbm", "lightgbm+cov"}
    cov = doc["models"]["lightgbm+cov"]
    nf = len(cov["features"])
    assert len(cov["gain_mean"]) == nf and len(cov["mean_abs_shap"]) == nf
    assert cov["n_fits"] == len(cov["gain_per_fit"]) == 2  # 4 origins, refit every 2 days
    # SHAP rows = the folds served by the last fit: 2 origins x 3 cells x 24 steps
    assert cov["n_rows"] == 2 * 3 * 24
    sample = pd.read_parquet(d / cov["sample_file"])
    assert len(sample) == cov["n_rows"] and f"shap::{cov['features'][0]}" in sample
    # univariate variant has no covariate features
    uni = doc["models"]["lightgbm"]
    assert not any(X.feature_group(f) in ("weather", "static", "special_days") for f in uni["features"])

    r = client.get(f"/api/experiments/{exp_id}/explain", params={"features": "temperature_c"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["available"] and body["missing"] == [] and not body["can_compute"]
    assert [m["model"] for m in body["not_tree"]] == ["seasonal_naive"]
    m = next(x for x in body["models"] if x["model"] == "lightgbm+cov")
    shares = [g["shap_share"] for g in m["group_shares"]]
    assert abs(sum(shares) - 1) < 1e-6 and abs(sum(g["gain_share"] for g in m["group_shares"]) - 1) < 1e-6
    assert {g["group"] for g in m["group_shares"]} >= {"target_lags", "weather", "static", "calendar"}
    shap = [f["shap"] for f in m["features"]]
    assert shap == sorted(shap, reverse=True)
    top3 = [f["feature"] for f in m["features"][:3]]
    assert set(top3) | {"temperature_c"} == set(m["dependence"])
    dep = m["dependence"]["temperature_c"]
    assert dep["kind"] == "numeric" and len(dep["x"]) == len(dep["shap"]) <= 2000
    bh = m["by_hour"]
    assert bh["hours"] == list(range(24)) and set(bh["mean_abs"]) == {g["group"] for g in m["group_shares"]}
    assert all(v >= 0 for v in bh["mean_abs"]["target_lags"])


def test_old_experiment_without_artifacts_then_posthoc(client, exp_id):
    d = settings.experiments_dir / exp_id
    before = json.loads((d / X.DIRNAME / X.SUMMARY).read_text(encoding="utf-8"))["models"]["lightgbm+cov"]
    shutil.rmtree(d / X.DIRNAME)
    from forecast_platform.api import util
    util.result_cache._d.clear()
    body = client.get(f"/api/experiments/{exp_id}/explain").json()
    assert not body["available"] and body["can_compute"]
    assert sorted(body["missing"]) == ["lightgbm", "lightgbm+cov"]

    assert client.post(f"/api/experiments/{exp_id}/explain", params={"models": "auto_ets"}).status_code == 400
    r = client.post(f"/api/experiments/{exp_id}/explain")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["available"] and body["source"] == "posthoc" and set(body["computed"]) == {"lightgbm", "lightgbm+cov"}
    after = json.loads((d / X.DIRNAME / X.SUMMARY).read_text(encoding="utf-8"))["models"]["lightgbm+cov"]
    # same inputs, same seed, same last-refit origin: the refitted booster reproduces the backtest one
    assert after["features"] == before["features"] and after["fit_origin"] == before["fit_origin"]
    assert after["n_rows"] == before["n_rows"]
    np.testing.assert_allclose(after["gain_per_fit"][-1]["gain"], before["gain_per_fit"][-1]["gain"], rtol=1e-6)
    np.testing.assert_allclose(after["mean_abs_shap"], before["mean_abs_shap"], rtol=1e-5, atol=1e-8)


def test_unknown_experiment(client):
    assert client.get("/api/experiments/e_nope/explain").status_code == 404
