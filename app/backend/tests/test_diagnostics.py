"""Diagnostics aggregations (evaluation/diagnostics.py) and GET /api/experiments/{id}/diagnostics."""
import numpy as np
import pandas as pd
import pytest

from forecast_platform.evaluation import metrics as M
from forecast_platform.evaluation.diagnostics import diagnostics, pareto_front
from tests.test_api import EXP, client, run_worker  # noqa: F401  (fixture re-export)


def make_points(seed=0, n_cells=4, n_origins=3, h=24):
    """Three models on the same grid: 'good' (small noise), 'bad' (large noise, biased up), 'naive'."""
    rng = np.random.default_rng(seed)
    rows = []
    for o in range(n_origins):
        origin = pd.Timestamp("2026-03-02") + pd.Timedelta(days=o)
        for c in range(n_cells):
            ds = pd.date_range(origin, periods=h, freq="h")
            y = 100 + 50 * np.sin(np.arange(h) / 24 * 2 * np.pi) + rng.normal(0, 5, h)
            for model, sd, shift in (("good", 2, 0.0), ("bad", 20, 15.0), ("naive", 10, 0.0)):
                f = y + rng.normal(0, sd, h) + shift
                rows.append(pd.DataFrame({
                    "unique_id": f"C{c}", "ds": ds, "origin": origin, "model": model, "p50": f,
                    "p10": f - 1.28 * sd * 1.5, "p90": f + 1.28 * sd * 1.5, "y": y, "scale": 10.0,
                    "step": np.arange(1, h + 1), "area_type": ["urban", "rural"][c % 2]}))
    pts = pd.concat(rows, ignore_index=True)
    pts.loc[5, "y"] = np.nan  # an outage point must be ignored
    return pts


STATUS = {m: {"model": m, "family": f, "use_exog": False, "status": "done", "fit_time": ft, "predict_time": 0.0,
              "n_fits": 1} for m, f, ft in (("good", "machine_learning", 10.0), ("bad", "deep_learning", 50.0),
                                            ("naive", "baseline", 0.1))}


def test_diagnostics_shapes_and_values():
    pts = make_points()
    d = diagnostics(pts, STATUS, "naive", 24)
    assert [m["model"] for m in d["models"]] == ["good", "naive", "bad"]
    # MASE matches the leaderboard rule
    lb = M.evaluate(pts, "naive").set_index("model")
    for m in d["models"]:
        assert m["mase"] == pytest.approx(lb.loc[m["model"], "mase"], rel=1e-5)
    # horizon: one row per model per step
    assert len(d["by_horizon"]) == 3 * 24
    assert {r["step"] for r in d["by_horizon"]} == set(range(1, 25))
    # hour / weekday grids
    assert {r["hour"] for r in d["by_hour"]} == set(range(24))
    assert {r["weekday"] for r in d["by_weekday"]} == {0, 1, 2}
    # calibration: coverage equals the metrics module
    cal = {r["model"]: r for r in d["calibration"]}
    for m in ("good", "bad", "naive"):
        g = pts[pts["model"] == m]
        assert cal[m]["coverage"] == pytest.approx(M.coverage(g["y"], g["p10"], g["p90"]), abs=1e-6)
        assert cal[m]["below_p10"] + cal[m]["coverage"] + cal[m]["above_p90"] == pytest.approx(1, abs=1e-6)
        assert cal[m]["pinball"] == pytest.approx(M.mean_pinball(g["y"], g["p10"], g["p50"], g["p90"]), rel=1e-5)
    # bias: 'bad' over-forecasts by ~15 on a mean of ~100
    bias = {r["model"]: r for r in d["bias"]["summary"]}
    assert bias["bad"]["bias_pct"] > 10 and abs(bias["good"]["bias_pct"]) < 2
    assert len(d["bias"]["by_actual"]) == 10


def test_ranks_and_win_rate():
    d = diagnostics(make_points(), STATUS, "naive", 24)
    r = d["ranks"]
    assert r["n_units"] == 4 * 3 and r["n_models"] == 3
    for row in r["rows"]:
        assert sum(row["counts"]) == r["n_units"]
    good = next(x for x in r["rows"] if x["model"] == "good")
    assert good["counts"][0] == r["n_units"] and good["mean_rank"] == 1
    w = d["win_rate"]
    i, j = w["models"].index("good"), w["models"].index("bad")
    assert w["matrix"][i][j] == 1.0 and w["matrix"][j][i] == 0.0
    assert w["matrix"][i][i] is None
    # complementary entries add to 1
    k = w["models"].index("naive")
    assert w["matrix"][i][k] + w["matrix"][k][i] == pytest.approx(1)
    assert w["dm_pvalue"][i][j] is not None and w["dm_pvalue"][i][j] < 0.05
    assert w["dm_pvalue"][i][j] == w["dm_pvalue"][j][i]


def test_cells_and_pareto():
    d = diagnostics(make_points(), STATUS, "naive", 24)
    c = d["cells"]
    assert c["n_cells"] == 4 and len(c["per_model"]["good"]) == 4
    assert all(row["best_model"] == "good" for row in c["worst"])
    med = [row["median_mase"] for row in c["worst"]]
    assert med == sorted(med, reverse=True)
    rt = {r["model"]: r for r in d["runtime"]}
    assert rt["naive"]["pareto"] and rt["good"]["pareto"] and not rt["bad"]["pareto"]
    assert pareto_front([{"model": "a", "runtime_sec": 1, "mase": 0.9}, {"model": "b", "runtime_sec": 2, "mase": 0.9},
                         {"model": "c", "runtime_sec": 3, "mase": 0.5}]) == ["a", "c"]


def test_diagnostics_endpoint(client):  # noqa: F811
    r = client.post("/api/experiments", json=EXP)
    assert r.status_code == 201, r.text
    assert run_worker() == 1
    exp_id = r.json()["id"]
    r = client.get(f"/api/experiments/{exp_id}/diagnostics")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["experiment_id"] == exp_id and d["segment"] == "all" and d["horizon"] == 24
    assert [m["model"] for m in d["models"]] == ["seasonal_naive"]
    for k in ("by_horizon", "by_hour", "by_weekday", "calibration", "ranks", "win_rate", "cells", "bias", "runtime"):
        assert k in d
    assert len({x["step"] for x in d["by_horizon"]}) == 24
    r = client.get(f"/api/experiments/{exp_id}/diagnostics", params={"segment": "peak:peak"})
    assert r.status_code == 200 and r.json()["segment"] == "peak:peak"
    assert client.get(f"/api/experiments/{exp_id}/diagnostics", params={"segment": "bogus"}).status_code == 400
    assert client.get("/api/experiments/e_nope/diagnostics").status_code == 404
