"""No feature used at forecast time may depend on information after the forecast origin."""
import sys
import types

import pandas as pd
import pytest

from forecast_platform.data.features import CovariateSpec, Panel
from tests.conftest import make_series, make_static, register_tiny_dataset

ORIGIN = pd.Timestamp("2026-02-15 00:00")
H = 24
PAST = ["active_devices", "avg_rsrp_dbm", "load_pct", "dl_mb"]


def _panel(series):
    return Panel(series, "traffic_mb", "h", H, CovariateSpec(past_only=list(PAST)), make_static(), seed=1)


def _perturb_after_origin(series):
    s = series.copy()
    m = s["timestamp"] >= ORIGIN
    for c in ("traffic_mb", "dl_mb", "ul_mb", "active_devices", "avg_rsrp_dbm", "load_pct"):
        s.loc[m, c] = s.loc[m, c] * 7 + 1000  # wild future values
    return s


def test_history_and_future_exog_ignore_the_future():
    base = make_series()
    p1, p2 = _panel(base), _panel(_perturb_after_origin(base))
    pd.testing.assert_frame_equal(p1.history(ORIGIN), p2.history(ORIGIN))
    f1, f2 = p1.future_exog(ORIGIN), p2.future_exog(ORIGIN)
    # weather is a simulated forecast from archive values by design; everything else must match
    cols = [c for c in f1.columns if c not in ("temperature_c", "precip_mm")]
    pd.testing.assert_frame_equal(f1[cols], f2[cols])
    assert "y" not in f1.columns
    assert not any(c in f1.columns for c in PAST)  # past-only columns only appear as lags


def test_history_strictly_before_origin_and_future_grid():
    p = _panel(make_series())
    assert p.history(ORIGIN)["ds"].max() < ORIGIN
    f = p.future_exog(ORIGIN)
    assert f["ds"].min() == ORIGIN and f["ds"].nunique() == H


def test_past_only_lags_shorter_than_horizon_are_rejected():
    with pytest.raises(ValueError):
        Panel(make_series(), "traffic_mb", "h", H, CovariateSpec(past_only=["active_devices"], past_only_lags=[1]))


def test_lag_columns_in_future_come_from_before_origin():
    s = make_series()
    f = _panel(s).future_exog(ORIGIN)
    src = s.assign(cell_id=s.cell_id.astype(str)).set_index(["cell_id", "timestamp"])["active_devices"]
    for _, r in f.sample(10, random_state=0).iterrows():
        src_ts = r["ds"] - pd.Timedelta(hours=H)
        assert src_ts < ORIGIN
        assert r[f"active_devices_lag{H}"] == pytest.approx(src.loc[(r["unique_id"], src_ts)])


def test_engine_never_passes_targets_to_predict(tmp_storage):
    """Run the engine with a spy model that records what it is given."""
    from forecast_platform.evaluation.backtest import ExperimentConfig, run_experiment
    from forecast_platform.models import registry
    from forecast_platform.models.base import BaseModel

    seen = {"fut_cols": set(), "pairs": [], "fit_max": []}

    class Spy(BaseModel):
        supports_exog = True

        def fit(self, train, static, cfg):
            seen["fit_max"].append(train["ds"].max())

        def predict(self, h, future_exog, quantiles=(0.1, 0.5, 0.9), history=None):
            seen["fut_cols"].update(future_exog.columns)
            seen["pairs"].append((history["ds"].max(), future_exog["ds"].min()))
            out = future_exog[["unique_id", "ds"]].copy()
            out["p10"] = out["p50"] = out["p90"] = 1.0
            return out

    mod = types.ModuleType("spy_mod")
    mod.Spy = Spy
    sys.modules["spy_mod"] = mod
    registry.register(registry.ModelInfo("spy", "spy", "machine_learning", "spy_mod", "Spy", True, True, True,
                                         "-", "-", presets={"standard": {}}))
    try:
        register_tiny_dataset()
        cfg = ExperimentConfig(dataset_id="tiny", models=["spy"], eval_start="2026-02-15",
                               eval_end="2026-02-18", train_start=None, covariates={"use": True, "study": False})
        run_experiment(cfg, tmp_storage / "exp")
    finally:
        registry.REGISTRY.pop("spy")
    assert seen["pairs"], "spy model was never called"
    assert "y" not in seen["fut_cols"]
    for hist_max, fut_min in seen["pairs"]:
        assert hist_max < fut_min
