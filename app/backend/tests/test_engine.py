import json

import pandas as pd
import pytest

from forecast_platform.evaluation.backtest import ExperimentConfig, run_experiment, validate_window
from tests.conftest import register_tiny_dataset


def test_baseline_backtest_outputs(tmp_storage):
    register_tiny_dataset()
    cfg = ExperimentConfig(dataset_id="tiny", models=["seasonal_naive", "not_a_model"],
                           eval_start="2026-02-15", eval_end="2026-02-20", train_start=None)
    s = run_experiment(cfg, tmp_storage / "exp")
    assert s["status"] == "done" and s["n_origins"] == 6
    assert s["models"]["not_a_model"]["status"] == "skipped"
    lb = pd.read_csv(tmp_storage / "exp" / "leaderboard.csv").set_index("model")
    assert lb.loc["seasonal_naive", "skill"] == 0
    assert lb.loc["not_a_model", "status"] == "skipped"
    pts = pd.read_parquet(tmp_storage / "exp" / "forecasts.parquet")
    assert {"unique_id", "ds", "origin", "model", "p10", "p50", "p90", "y"} <= set(pts.columns)
    assert (pts["p10"] <= pts["p50"]).all() and (pts["p50"] <= pts["p90"]).all()
    conf = json.loads((tmp_storage / "exp" / "config.json").read_text())
    assert conf["data_file_hash"] and conf["library_versions"]["pandas"]


def test_locked_october_needs_final_evaluation():
    meta = {"kind": "builtin", "start": "2025-11-01", "end": "2026-10-31 23:45"}
    with pytest.raises(ValueError, match="locked"):
        validate_window(ExperimentConfig(eval_start="2026-10-01", eval_end="2026-10-14"), meta)
    validate_window(ExperimentConfig(eval_start="2026-10-01", eval_end="2026-10-14", final_evaluation=True), meta)
