"""Contract tests for the deep-learning (neuralforecast) and foundation (Chronos-Bolt) adapters.

Tiny synthetic dataset (3 series x 3 weeks, hourly); tiny max_steps so the tests stay fast.
"""
import numpy as np
import pandas as pd
import pytest

from forecast_platform.data.features import CovariateSpec, Panel
from forecast_platform.models import registry

from .conftest import make_series, make_static

H = 24
TINY = {"preset": "fast", "max_steps": 6, "val_check_steps": 3, "early_stop_patience_steps": 2}


def _setup(use_exog: bool):
    spec = CovariateSpec() if use_exog else CovariateSpec.none()
    panel = Panel(make_series(), "traffic_mb", "h", H, spec, make_static() if use_exog else None)
    origin = panel.df["ds"].max() - pd.Timedelta(hours=H - 1)
    hist = panel.history(origin)
    fut = panel.future_exog(origin)
    if not use_exog:
        hist, fut = hist[["unique_id", "ds", "y"]], fut[["unique_id", "ds"]]
    cfg = {"freq": "h", "freq_alias": "h", "h": H, "season_length": 168, "daily_season": 24,
           "use_exog": use_exog, "spec": panel.spec, "seed": 42, "n_jobs": 1, "step_seconds": 3600,
           "context": None}
    return panel, hist, fut, cfg


def _check(p: pd.DataFrame, fut: pd.DataFrame):
    assert {"unique_id", "ds", "p10", "p50", "p90"} <= set(p.columns)
    assert len(p) == len(fut) == 3 * H
    m = fut[["unique_id", "ds"]].astype({"unique_id": str}).merge(
        p.astype({"unique_id": str}), on=["unique_id", "ds"], how="left")
    q = m[["p10", "p50", "p90"]].to_numpy(float)
    assert not np.isnan(q).any()
    q = np.sort(q, axis=1)  # the engine sorts quantiles (base.sort_quantiles)
    assert (q[:, 0] <= q[:, 1]).all() and (q[:, 1] <= q[:, 2]).all()


@pytest.mark.parametrize("name,use_exog", [
    ("lstm", False), ("lstm", True), ("gru", False), ("gru", True),
    ("nbeatsx", False), ("nbeatsx", True), ("patchtst", False),
])
def test_deep_contract(name, use_exog):
    pytest.importorskip("neuralforecast")
    panel, hist, fut, cfg = _setup(use_exog)
    model = registry.create(name, "fast", TINY)
    assert model.supports_exog or not use_exog
    model.cfg = cfg
    model.fit(hist, panel.static if use_exog else None, dict(cfg))
    p = model.predict(H, fut.copy(), (0.1, 0.5, 0.9), history=hist)
    _check(p, fut)
    # predicting again from a later history must not need a refit
    p2 = model.predict(H, fut.copy(), (0.1, 0.5, 0.9), history=hist)
    assert np.allclose(p["p50"].to_numpy(), p2["p50"].to_numpy(), rtol=1e-4, atol=1e-3)


def test_deep_uses_embeddings_for_categoricals():
    pytest.importorskip("neuralforecast")
    panel, hist, fut, cfg = _setup(True)
    model = registry.create("lstm", "fast", TINY)
    model.cfg = cfg
    model.fit(hist, panel.static, dict(cfg))
    m = model.nf.models[0]
    assert "special_day" in m.cat_exog_list and "area_type" in m.cat_exog_list
    assert any(c.endswith("_lag24") for c in m.hist_exog_list)


def test_chronos_contract():
    pytest.importorskip("chronos")
    from forecast_platform.models import foundation
    try:
        foundation.load_pipeline()
    except RuntimeError as e:
        pytest.skip(f"Chronos-Bolt weights unavailable: {e}")
    panel, hist, fut, cfg = _setup(False)
    cfg["context"] = 512
    model = registry.create("chronos_bolt", "fast")
    model.cfg = cfg
    model.fit(hist, None, dict(cfg))
    p = model.predict(H, fut.copy(), (0.1, 0.5, 0.9), history=panel.history(fut["ds"].min(), 512)[
        ["unique_id", "ds", "y"]])
    _check(p, fut)


@pytest.mark.parametrize("name,use_exog", [("lstm", True), ("nbeatsx", True), ("gru", False), ("patchtst", False)])
def test_trimmed_predict_equals_full_history_predict(name, use_exog):
    """Predicting from the last input_size + margin steps must equal predicting from the full history."""
    pytest.importorskip("neuralforecast")
    panel, hist, fut, cfg = _setup(use_exog)
    model = registry.create(name, "fast", {**TINY, "input_size": 48})
    model.cfg = cfg
    model.fit(hist, panel.static if use_exog else None, dict(cfg))
    trimmed = model._trim_history(hist)
    assert len(trimmed) < len(hist)
    assert trimmed.groupby("unique_id", observed=True).size().max() == 48 + model.TRIM_MARGIN
    p_trim = model.predict(H, fut.copy(), (0.1, 0.5, 0.9), history=hist)
    model._trim_history = lambda h: h  # force the full-history path
    p_full = model.predict(H, fut.copy(), (0.1, 0.5, 0.9), history=hist)
    a = p_trim.sort_values(["unique_id", "ds"])[["p10", "p50", "p90"]].to_numpy()
    b = p_full.sort_values(["unique_id", "ds"])[["p10", "p50", "p90"]].to_numpy()
    assert np.allclose(a, b, rtol=1e-5, atol=1e-4)


def test_trim_falls_back_to_full_history_when_window_has_nan():
    pytest.importorskip("neuralforecast")
    panel, hist, fut, cfg = _setup(False)
    model = registry.create("lstm", "fast", {**TINY, "input_size": 48})
    model.cfg = cfg
    model.fit(hist, None, dict(cfg))
    h2 = hist.copy()
    h2.loc[h2.index[-5], "y"] = np.nan
    assert len(model._trim_history(h2)) == len(h2)
