"""Post-hoc ensembles (evaluation/ensemble.py): no leakage, combination rules, quantile order, API."""
import numpy as np
import pandas as pd
import pytest

from forecast_platform.evaluation import ensemble as E
from forecast_platform.evaluation import metrics as M
from tests.test_api import EXP, client, run_worker  # noqa: F401  (fixture re-export)

NOISE = {"m_a": 2.0, "m_b": 4.0, "m_c": 6.0, "m_d": 12.0, "m_e": 20.0, "naive": 10.0}


def make_points(seed=0, n_cells=3, n_origins=5, h=24, step_hours=24):
    rng = np.random.default_rng(seed)
    rows = []
    for o in range(n_origins):
        origin = pd.Timestamp("2026-03-02") + pd.Timedelta(hours=o * step_hours)
        for c in range(n_cells):
            ds = pd.date_range(origin, periods=h, freq="h")
            y = 100 + 50 * np.sin(np.arange(h) / 24 * 2 * np.pi) + rng.normal(0, 5, h)
            for model, sd in NOISE.items():
                f = np.clip(y + rng.normal(0, sd, h), 0, None)
                rows.append(pd.DataFrame({
                    "unique_id": f"C{c}", "ds": ds, "origin": origin, "model": model, "p50": f,
                    "p10": f - 1.3 * sd, "p90": f + 1.3 * sd, "y": y, "scale": 10.0 + c,
                    "step": np.arange(1, h + 1), "area_type": ["urban", "rural", "campus"][c % 3]}))
    pts = pd.concat(rows, ignore_index=True)
    pts["model"] = pts["model"].astype("category")
    return pts


def _plans(pts):
    members = E._members(pts, "naive")
    meta, wide = E._wide(pts, members)
    return E.plan(meta, wide["p50"])


def test_first_origin_falls_back_to_equal_weights():
    pl = _plans(make_points())
    first = pl[0]
    assert first["fallback"] and first["n_history_points"] == 0
    assert set(first["top"]) == {"m_a", "m_b", "m_c", "m_d", "m_e"}
    assert all(w == pytest.approx(0.2) for w in first["weights"].values())
    later = pl[1:]
    assert not any(p["fallback"] for p in later)
    assert all(p["top"] == ["m_a", "m_b", "m_c"] for p in later)  # least noisy members
    assert "naive" not in later[0]["weights"]  # baseline never a member
    w = later[-1]["weights"]
    assert sum(w.values()) == pytest.approx(1.0) and w["m_a"] > w["m_b"] > w["m_e"]


@pytest.mark.parametrize("step_hours", [24, 12])
def test_no_leakage_future_errors_do_not_change_past_choices(step_hours):
    pts = make_points(step_hours=step_hours)
    origins = sorted(pts["origin"].unique())
    k = 2
    ok = pd.Timestamp(origins[k])
    base_plan = _plans(pts)
    base_ens, _ = E.build_ensembles(pts, "naive")
    # perturb everything that is not observed before origin k: actuals at ds >= o_k and the forecasts of
    # later origins (make the best model terrible from then on)
    pert = pts.copy()
    fut = pert["ds"] >= ok
    pert.loc[fut, "y"] = pert.loc[fut, "y"] * 3 + 500
    later = (pert["origin"] > ok) & (pert["model"] == "m_a")
    pert.loc[later, ["p10", "p50", "p90"]] += 1000
    new_plan = _plans(pert)
    for a, b in zip(base_plan[: k + 1], new_plan[: k + 1]):
        assert a["top"] == b["top"] and a["weights"] == pytest.approx(b["weights"]) and a["scores"] == pytest.approx(b["scores"])
    # the test is sensitive: later origins do react to the perturbation
    assert any(a["weights"] != pytest.approx(b["weights"]) for a, b in zip(base_plan[k + 1:], new_plan[k + 1:]))
    # and the ensemble forecasts issued at origins <= k are unchanged
    new_ens, _ = E.build_ensembles(pert, "naive")
    key = ["model", "unique_id", "origin", "ds"]
    sel = lambda d: d[d["origin"] <= ok].sort_values(key).reset_index(drop=True)  # noqa: E731
    np.testing.assert_allclose(sel(base_ens)[["p10", "p50", "p90"]].to_numpy(), sel(new_ens)[["p10", "p50", "p90"]].to_numpy())


def test_history_excludes_targets_not_yet_observed():
    """With 12 h steps and a 24 h horizon, the previous origin's second half is not observed yet."""
    pts = make_points(step_hours=12, n_cells=1)
    pl = _plans(pts)
    # origin 1 (12 h after origin 0) only sees the first 12 targets of origin 0
    assert pl[1]["n_history_points"] == 12
    assert pl[2]["n_history_points"] == 24 + 12


def test_mean_and_median_combinations():
    pts = make_points()
    ens, info = E.build_ensembles(pts, "naive")
    key = ["unique_id", "origin", "ds"]
    wide = pts.assign(model=pts["model"].astype(str)).pivot_table(index=key, columns="model", values=["p10", "p50", "p90"])
    origins = sorted(pts["origin"].unique())
    per_origin = {pd.Timestamp(p["origin"]): p for p in info["per_origin"]}
    members = ["m_a", "m_b", "m_c", "m_d", "m_e"]
    for o in (origins[0], origins[-1]):
        p = per_origin[pd.Timestamp(o)]
        top = p["top"]
        for q in ("p10", "p50", "p90"):
            w = wide[q].xs(o, level="origin")
            got = {v: ens[(ens["model"] == v) & (ens["origin"] == o)].set_index(["unique_id", "ds"])[q].reindex(w.index)
                   for v in E.VARIANTS}
            np.testing.assert_allclose(got["ens_mean_top3"], w[top].mean(axis=1))
            np.testing.assert_allclose(got["ens_median_top3"], w[top].median(axis=1))
            np.testing.assert_allclose(got["ens_all_median"], w[members].median(axis=1))
            wts = pd.Series(p["weights"])
            np.testing.assert_allclose(got["ens_stacked"], (w[wts.index] * wts / wts.sum()).sum(axis=1), rtol=1e-3)
    assert len(per_origin[pd.Timestamp(origins[0])]["top"]) == 5  # fallback: top-3 variants use all members


def test_quantile_order_and_same_scale():
    pts = make_points(seed=3)
    # one member with crossed quantiles must not break the ensemble order
    bad = pts["model"] == "m_e"
    pts.loc[bad, "p10"], pts.loc[bad, "p90"] = pts.loc[bad, "p90"].to_numpy(), pts.loc[bad, "p10"].to_numpy()
    allp, status, info = E.with_ensembles(pts, {m: {"model": m, "family": "x", "use_exog": False, "status": "done",
                                                    "fit_time": 1.0, "predict_time": 0.5, "n_fits": 1}
                                                for m in NOISE}, "naive")
    ens = allp[allp["model"].str.startswith("ens_")]
    assert len(ens) == 4 * len(pts[pts["model"] == "naive"])
    assert (ens["p10"] <= ens["p50"]).all() and (ens["p50"] <= ens["p90"]).all()
    key = ["unique_id", "origin", "ds"]
    ref = pts[pts["model"] == "naive"].set_index(key)
    for v in E.VARIANTS:
        e = ens[ens["model"] == v].set_index(key).reindex(ref.index)
        np.testing.assert_array_equal(e["scale"].to_numpy(), ref["scale"].to_numpy())
        np.testing.assert_array_equal(e["y"].to_numpy(), ref["y"].to_numpy())
    assert status["ens_stacked"]["family"] == "ensemble" and status["ens_stacked"]["fit_time"] == pytest.approx(5.0)
    # identical members -> every ensemble equals that member, so its MASE is identical (same scale)
    same = pts.copy()
    for m in ("m_b", "m_c", "m_d", "m_e"):
        same.loc[same["model"] == m, ["p10", "p50", "p90"]] = same.loc[same["model"] == "m_a", ["p10", "p50", "p90"]].to_numpy()
    allp, _, _ = E.with_ensembles(same, {}, "naive")
    lb = M.evaluate(allp, "naive").set_index("model")
    for v in E.VARIANTS:
        assert lb.loc[v, "mase"] == pytest.approx(lb.loc["m_a", "mase"])


def test_needs_two_members():
    pts = make_points()
    pts = pts[pts["model"].isin(["naive", "m_a"])]
    ens, info = E.build_ensembles(pts, "naive")
    assert ens.empty and not info["available"]


def test_ensembles_endpoint(client):  # noqa: F811
    from forecast_platform.api import util
    from forecast_platform.core.config import settings
    r = client.post("/api/experiments", json=EXP)
    assert run_worker() == 1
    eid = r.json()["id"]
    # add two fake members to the stored forecasts (noisy copies of the baseline)
    p = settings.experiments_dir / eid / "forecasts.parquet"
    pts = pd.read_parquet(p)
    rng = np.random.default_rng(0)
    extra = []
    for m, sd in (("fake_a", 0.05), ("fake_b", 0.2)):
        f = pts.copy()
        f["model"] = m
        mult = rng.lognormal(0, sd, len(f))
        f[["p10", "p50", "p90"]] = f[["p10", "p50", "p90"]].to_numpy() * mult[:, None]
        extra.append(f)
    allp = pd.concat([pts.assign(model=pts["model"].astype(str))] + extra, ignore_index=True)
    allp.to_parquet(p)
    util.points_cache._d.clear()
    util.result_cache._d.clear()
    plain = client.get(f"/api/experiments/{eid}/leaderboard").json()
    assert not any(r["family"] == "ensemble" for r in plain["rows"]) and plain["ensembles"] is None
    lb = client.get(f"/api/experiments/{eid}/leaderboard", params={"ensembles": 1}).json()
    ens_rows = [r for r in lb["rows"] if r["family"] == "ensemble"]
    assert sorted(r["model"] for r in ens_rows) == sorted(E.VARIANTS)
    assert all(r["mase"] > 0 and r["status"] == "done" and not r["is_baseline"] for r in ens_rows)
    assert lb["ensembles"]["available"] and lb["ensembles"]["per_origin"][0]["fallback"]
    # single-model rows are unchanged by adding the ensembles
    m0 = {r["model"]: r["mase"] for r in plain["rows"]}
    assert all(r["mase"] == pytest.approx(m0[r["model"]]) for r in lb["rows"] if r["model"] in m0)
    seg = client.get(f"/api/experiments/{eid}/leaderboard", params={"ensembles": 1, "segment": "peak:peak"}).json()
    assert any(r["family"] == "ensemble" and r["mase"] for r in seg["rows"])
    d = client.get(f"/api/experiments/{eid}/diagnostics", params={"ensembles": 1}).json()
    fams = {m["model"]: m["family"] for m in d["models"]}
    assert fams["ens_stacked"] == "ensemble" and "ens_mean_top3" in d["win_rate"]["models"]
    assert "ens_mean_top3" not in [m["model"] for m in client.get(f"/api/experiments/{eid}/diagnostics").json()["models"]]
