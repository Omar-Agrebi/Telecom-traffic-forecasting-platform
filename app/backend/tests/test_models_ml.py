"""Contract tests of the global ML adapters (LightGBM / XGBoost via mlforecast)."""
import numpy as np
import pandas as pd
import pytest

from forecast_platform.data.features import CovariateSpec, Panel
from tests.conftest import make_series, make_static, register_tiny_dataset

pytest.importorskip("mlforecast")

H = 24
ORIGIN = pd.Timestamp("2026-02-18 00:00")
FAST = {"n_estimators": 30, "n_windows": 3}


def _cfg(spec, use_exog):
    return {"freq": "h", "freq_alias": "h", "h": H, "season_length": 168, "daily_season": 24,
            "use_exog": use_exog, "spec": spec, "seed": 42, "n_jobs": 2, "step_seconds": 3600,
            "context": None}


@pytest.fixture(scope="module")
def panel():
    spec = CovariateSpec(past_only=["active_devices", "avg_rsrp_dbm"])
    return Panel(make_series(), "traffic_mb", "h", H, spec, make_static(), seed=1)


@pytest.mark.parametrize("cls_name", ["LightGBMModel", "XGBoostModel"])
@pytest.mark.parametrize("use_exog", [False, True])
def test_contract(panel, cls_name, use_exog):
    from forecast_platform.models import ml
    model = getattr(ml, cls_name)(dict(FAST))
    cfg = _cfg(panel.spec, use_exog)
    model.cfg = cfg
    hist = panel.history(ORIGIN)
    fut = panel.future_exog(ORIGIN)
    if not use_exog:
        hist, fut = hist[["unique_id", "ds", "y"]], fut[["unique_id", "ds"]]
    model.fit(hist, panel.static if use_exog else None, dict(cfg))
    # predict from a later history without refitting (between refits)
    later = ORIGIN + pd.Timedelta(days=1)
    hist2 = panel.history(later)
    fut2 = panel.future_exog(later)
    if not use_exog:
        hist2, fut2 = hist2[["unique_id", "ds", "y"]], fut2[["unique_id", "ds"]]
    for h_, f_, o in ((hist, fut, ORIGIN), (hist2, fut2, later)):
        out = model.predict(H, f_.copy(), (0.1, 0.5, 0.9), history=h_)
        assert {"unique_id", "ds", "p10", "p50", "p90"} <= set(out.columns)
        assert len(out) == 3 * H
        assert not out[["p10", "p50", "p90"]].isna().any().any()
        assert (out["p10"] <= out["p50"] + 1e-9).all() and (out["p50"] <= out["p90"] + 1e-9).all()
        assert (out["p90"] - out["p10"]).mean() > 0  # conformal intervals have width
        assert out["ds"].min() == o and out["ds"].nunique() == H
        grid = f_[["unique_id", "ds"]].astype({"unique_id": str})
        assert len(grid.merge(out, on=["unique_id", "ds"])) == 3 * H
    if use_exog:
        feats = model.mlf.ts.features_order_
        assert "area_type" in feats and "special_day" in feats and "active_devices_lag24" in feats
    else:
        assert all(not c.startswith(("special_day", "area_type", "temperature")) for c in model.mlf.ts.features_order_)


def test_future_targets_do_not_change_forecast(panel):
    """Wild targets after the origin must not change the forecast (only history is used)."""
    from forecast_platform.models.ml import LightGBMModel
    s = make_series()
    s2 = s.copy()
    m = s2["timestamp"] >= ORIGIN
    s2.loc[m, "traffic_mb"] = s2.loc[m, "traffic_mb"] * 7 + 1000
    outs = []
    for series in (s, s2):
        p = Panel(series, "traffic_mb", "h", H, CovariateSpec.none(), None, seed=1)
        model = LightGBMModel(dict(FAST))
        cfg = _cfg(p.spec, False)
        model.cfg = cfg
        hist = p.history(ORIGIN)[["unique_id", "ds", "y"]]
        model.fit(hist, None, dict(cfg))
        outs.append(model.predict(H, p.future_exog(ORIGIN)[["unique_id", "ds"]], history=hist))
    pd.testing.assert_frame_equal(outs[0], outs[1])


def test_engine_runs_ml_models(tmp_storage):
    from forecast_platform.evaluation.backtest import ExperimentConfig, run_experiment
    register_tiny_dataset("tiny_ml", days=28)
    cfg = ExperimentConfig(dataset_id="tiny_ml", train_start=None, eval_start="2026-02-22",
                           eval_end="2026-02-24", validation_start="2026-02-15",
                           validation_end="2026-02-21", step=24, refit_every=48,
                           models=["seasonal_naive", "lightgbm", "xgboost"], preset="fast",
                           model_params={"lightgbm": FAST, "xgboost": FAST}, n_jobs=2)
    summary = run_experiment(cfg, tmp_storage / "exp_ml")
    st = summary["models"]
    for v in ("lightgbm", "lightgbm+cov", "xgboost", "xgboost+cov"):
        assert st[v]["status"] == "done", st[v].get("error")
    lb = pd.read_csv(tmp_storage / "exp_ml" / "leaderboard.csv")
    assert np.isfinite(lb.loc[lb["model"] == "lightgbm", "mase"]).all()
