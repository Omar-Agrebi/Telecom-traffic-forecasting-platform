import numpy as np
import pandas as pd
import pytest

from forecast_platform.evaluation import metrics as M


def test_basic_metrics_hand_computed():
    y = np.array([10.0, 0.0, 5.0, np.nan])
    f = np.array([8.0, 0.0, 6.0, 3.0])
    assert M.mae(y, f) == pytest.approx((2 + 0 + 1) / 3)
    assert M.rmse(y, f) == pytest.approx(np.sqrt((4 + 0 + 1) / 3))
    assert M.wape(y, f) == pytest.approx(3 / 15)
    # sMAPE skips the point where both are 0
    assert M.smape(y, f) == pytest.approx(np.mean([2 * 2 / 18, 2 * 1 / 11]))


def test_wape_all_zero_actuals_is_nan():
    assert np.isnan(M.wape([0, 0], [1, 2]))


def test_mase_pinball_coverage():
    y = np.array([10.0, 20.0])
    f = np.array([12.0, 18.0])
    assert M.mase(y, f, np.array([4.0, 4.0])) == pytest.approx(0.5)
    # tau 0.9: over-forecast by 2 costs 0.1*2, under-forecast by 2 costs 0.9*2
    assert M.pinball(y, f, 0.9) == pytest.approx((0.1 * 2 + 0.9 * 2) / 2)
    assert M.coverage(y, [9, 21], [11, 22]) == pytest.approx(0.5)


def test_evaluate_skill_and_rank():
    rows = []
    for uid in ("a", "b"):
        for t in range(4):
            y = 10.0 + t
            base = dict(unique_id=uid, ds=pd.Timestamp("2026-01-01") + pd.Timedelta(hours=t),
                        origin=pd.Timestamp("2026-01-01"), y=y, scale=1.0)
            rows.append({**base, "model": "seasonal_naive", "p10": y - 3, "p50": y + 2, "p90": y + 4})
            rows.append({**base, "model": "good", "p10": y - 1, "p50": y + 1, "p90": y + 1.5})
    lb = M.evaluate(pd.DataFrame(rows)).set_index("model")
    assert lb.loc["seasonal_naive", "skill"] == pytest.approx(0.0)
    assert lb.loc["good", "skill"] == pytest.approx(0.5)
    assert lb.loc["good", "mase"] == pytest.approx(1.0)
    assert lb.loc["good", "mean_rank"] == 1.0


def test_nan_actuals_excluded():
    df = pd.DataFrame({"unique_id": "a", "ds": pd.date_range("2026-01-01", periods=3, freq="h"),
                       "origin": pd.Timestamp("2026-01-01"), "model": "seasonal_naive", "scale": 1.0,
                       "y": [1.0, np.nan, 3.0], "p10": 0.0, "p50": [1.0, 100.0, 3.0], "p90": 5.0})
    r = M.evaluate(df).iloc[0]
    assert r["mae"] == 0 and r["n_points"] == 2
