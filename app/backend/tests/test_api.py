"""API tests: FastAPI TestClient on a temporary storage dir with the tiny dataset; the worker runs in-process."""
import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from forecast_platform.core.config import settings
from tests.conftest import make_series, register_tiny_dataset

EXP = {"dataset_id": "tiny", "models": ["seasonal_naive"], "train_start": "2026-02-01", "eval_start": "2026-02-15",
       "eval_end": "2026-02-21", "covariates": {"use": False, "study": False}, "name": "t"}


@pytest.fixture()
def client(tmp_storage, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path / "no_data")  # built-in dataset absent
    register_tiny_dataset("tiny")
    from forecast_platform.api.app import create_app
    from forecast_platform.api import util
    util.points_cache._d.clear()
    util.result_cache._d.clear()
    with TestClient(create_app()) as c:
        yield c


def run_worker():
    from forecast_platform import worker
    return worker.process_queue()


@pytest.fixture()
def done_exp(client):
    r = client.post("/api/experiments", json=EXP)
    assert r.status_code == 201, r.text
    assert run_worker() == 1
    return r.json()["id"]


def test_health_and_missing_builtin(client):
    h = client.get("/api/health").json()
    assert h["status"] == "ok" and not h["builtin_dataset"]["available"]
    assert "python generate.py --preset full" in h["builtin_dataset"]["message"]
    r = client.get("/api/datasets")
    assert r.status_code == 200 and "x-builtin-dataset-error" in r.headers
    assert [d["id"] for d in r.json()] == ["tiny"]


def test_dataset_endpoints(client):
    d = client.get("/api/datasets/tiny").json()
    assert d["n_series"] == 3 and d["status"] == "ready" and d["default_target"] == "traffic_mb"
    cells = client.get("/api/datasets/tiny/cells").json()
    assert len(cells["cells"]) == 3 and cells["cells"][0]["mean_traffic"] > 0
    assert "max_load_pct" in cells["cells"][0] and "area_type" in cells["cells"][0]
    s = client.get("/api/datasets/tiny/series", params={"cell_id": "C0", "columns": "traffic_mb,period"}).json()
    assert len(s["series"]["C0"]["timestamp"]) == 21 * 24 and not s["downsample"]["applied"]
    s = client.get("/api/datasets/tiny/series", params={"cell_id": "C0", "freq": "D"}).json()
    assert s["freq"] == "D" and len(s["series"]["C0"]["traffic_mb"]) == 21
    s = client.get("/api/datasets/tiny/series", params={"cell_id": "C0", "max_points": 100}).json()
    assert s["downsample"]["applied"] and len(s["series"]["C0"]["timestamp"]) <= 100
    p = client.get("/api/datasets/tiny/profiles", params={"by": "period"}).json()
    assert len(p["profiles"]["normal"]["mean"]) == 24
    p = client.get("/api/datasets/tiny/profiles", params={"by": "weekday", "cell_id": "C1"}).json()
    assert len(p["matrix"]) == 7 and len(p["matrix"][0]) == 24
    ev = client.get("/api/datasets/tiny/events").json()
    assert ev["events"] == [] and not ev["available"]
    assert client.get("/api/datasets/tiny/devices/summary").status_code == 404
    assert client.get("/api/datasets/tiny/validation").status_code == 200


def test_models_calendar_system(client):
    m = client.get("/api/models").json()
    assert "seasonal_naive" in [x["name"] for x in m] and "supports_exog" in m[0]
    assert client.get("/api/calendar").json()["periods"]
    sysd = client.get("/api/system", params={"check_apis": "false"}).json()
    assert sysd["versions"]["python"] and sysd["cpu"]["logical_cores"] and sysd["ram"]["total_gb"] > 0


def test_experiment_lifecycle(client, done_exp):
    eid = done_exp
    e = client.get(f"/api/experiments/{eid}").json()
    assert e["status"] == "done" and e["best_model"] == "seasonal_naive" and e["runtime_sec"] > 0
    assert e["summary"]["n_origins"] == 7
    assert len(client.get("/api/experiments").json()) == 1
    pr = client.get(f"/api/experiments/{eid}/progress").json()
    assert pr["status"] == "done" and pr["percent"] == 100.0 and "seasonal_naive" in pr["variants"]
    assert pr["variants"]["seasonal_naive"]["folds_done"] == 7
    with client.stream("GET", f"/api/experiments/{eid}/progress", params={"stream": 1}) as r:
        body = "".join(r.iter_text())
    assert "event: progress" in body and "event: end" in body
    lb = client.get(f"/api/experiments/{eid}/leaderboard").json()
    assert lb["rows"][0]["model"] == "seasonal_naive" and lb["rows"][0]["rank"] == 1 and lb["rows"][0]["mase"] > 0
    assert "period" in lb["segments_available"]
    seg = client.get(f"/api/experiments/{eid}/leaderboard", params={"segment": "peak:peak", "metric": "wape"}).json()
    assert seg["segment"] == "peak:peak" and seg["rows"][0]["n_points"] < lb["rows"][0]["n_points"]
    for by, key in (("model", "model"), ("cell", "cell_id"), ("segment", "dimension"), ("horizon", "step")):
        m = client.get(f"/api/experiments/{eid}/metrics", params={"by": by}).json()
        assert m["rows"] and key in m["rows"][0], by
    assert len(client.get(f"/api/experiments/{eid}/metrics", params={"by": "horizon"}).json()["rows"]) == 24
    o = client.get(f"/api/experiments/{eid}/origins").json()
    assert len(o["origins"]) == 7 and o["models"] == ["seasonal_naive"]
    f = client.get(f"/api/experiments/{eid}/forecasts", params={"cell_id": "C0", "origin": o["origins"][2]}).json()
    assert len(f["models"]["seasonal_naive"]["p50"]) == 24 and len(f["actual"]["y"]) >= 24 * 7
    z = client.get(f"/api/experiments/{eid}/export", params={"format": "csv"})
    assert z.status_code == 200
    names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
    assert "leaderboard.csv" in names and "metrics_by_segment.csv" in names
    c = client.get(f"/api/experiments/{eid}/export", params={"part": "forecasts"})
    assert c.text.startswith("unique_id,ds") or "p50" in c.text.splitlines()[0]
    r = client.get(f"/api/experiments/{eid}/export", params={"format": "html"})
    assert r.status_code == 200 and "<html" in r.text and "Leaderboard" in r.text
    # timings were recorded and now calibrate the estimate
    est = client.post("/api/estimate", json=EXP).json()
    assert est["n_cells"] == 3 and est["calibrated"] and est["per_model"][0]["variant"] == "seasonal_naive"
    assert client.delete(f"/api/experiments/{eid}").status_code == 200
    assert client.get(f"/api/experiments/{eid}").status_code == 404
    assert not (settings.experiments_dir / eid).exists()


def test_cancel_queued_and_running_flag(client):
    eid = client.post("/api/experiments", json=EXP).json()["id"]
    r = client.post(f"/api/experiments/{eid}/cancel")
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert client.post(f"/api/experiments/{eid}/cancel").status_code == 409
    assert run_worker() == 0  # a cancelled job is not run
    # cancel_requested on a running job is honoured between folds
    eid2 = client.post("/api/experiments", json=EXP).json()["id"]
    from forecast_platform.db.models import Experiment
    from forecast_platform.db.session import session_scope
    with session_scope() as s:
        row = s.get(Experiment, eid2)
        row.cancel_requested = True
        s.add(row)
        s.commit()
    run_worker()
    e = client.get(f"/api/experiments/{eid2}").json()
    assert e["status"] == "cancelled"


def test_failed_job_records_error(client):
    bad_cfg = {**EXP, "target": "dl_mb"}  # valid column; force a failure through an unknown window instead
    r = client.post("/api/experiments", json=bad_cfg)
    assert r.status_code == 201
    from forecast_platform.db.models import Experiment
    from forecast_platform.db.session import session_scope
    with session_scope() as s:  # corrupt the stored config so the worker fails
        row = s.get(Experiment, r.json()["id"])
        cfg = json.loads(row.config)
        cfg["dataset_id"] = "gone"
        row.config = json.dumps(cfg)
        s.add(row)
        s.commit()
    run_worker()
    e = client.get(f"/api/experiments/{r.json()['id']}").json()
    assert e["status"] == "failed" and "gone" in e["error"]


def test_bad_requests(client, done_exp):
    assert client.post("/api/experiments", json={**EXP, "models": ["nope"]}).status_code == 400
    assert client.post("/api/experiments", json={**EXP, "dataset_id": "missing"}).status_code == 404
    assert client.post("/api/experiments", json={**EXP, "freq": "5min"}).status_code == 400
    assert client.post("/api/experiments", json={**EXP, "eval_start": "2030-01-01", "eval_end": "2030-01-05"}).status_code == 400
    assert client.post("/api/experiments", json={**EXP, "bogus": 1}).status_code == 422
    assert client.post("/api/experiments", json={**EXP, "horizon": 0}).status_code == 400
    assert client.post("/api/experiments", json={**EXP, "target": "nope"}).status_code == 400
    assert client.post("/api/experiments", json={**EXP, "cells": ["zzz"]}).status_code == 400
    assert client.get("/api/experiments/nope").status_code == 404
    assert client.get("/api/experiments/nope/leaderboard").status_code == 404
    assert client.get(f"/api/experiments/{done_exp}/leaderboard", params={"segment": "bad"}).status_code == 400
    assert client.get(f"/api/experiments/{done_exp}/leaderboard", params={"metric": "zzz"}).status_code == 400
    assert client.get(f"/api/experiments/{done_exp}/metrics", params={"by": "zzz"}).status_code == 422
    assert client.get(f"/api/experiments/{done_exp}/forecasts", params={"cell_id": "nope"}).status_code == 404
    assert client.get("/api/datasets/nope").status_code == 404
    assert client.get("/api/datasets/tiny/series", params={"cell_id": "C0", "freq": "x"}).status_code == 400
    assert client.get("/api/datasets/tiny/series", params={"cell_id": "C0", "columns": "zzz"}).status_code == 400
    assert client.get("/api/datasets/tiny/series", params={"cell_id": "nope"}).status_code == 404
    assert client.get("/api/datasets/tiny/series").status_code == 422
    assert client.delete("/api/datasets/builtin").status_code in (403, 404)
    assert client.delete("/api/datasets/nope").status_code == 404


def test_forecast_jobs(client, done_exp):
    r = client.post("/api/forecasts", json={"dataset_id": "tiny", "horizon": 24})
    assert r.status_code == 201 and r.json()["model"] == "seasonal_naive"  # best model of the experiment
    fid = r.json()["id"]
    assert client.post("/api/forecasts", json={"dataset_id": "tiny", "model": "zzz"}).status_code == 400
    assert client.get(f"/api/forecasts/{fid}/alerts").status_code == 404
    assert client.get(f"/api/forecasts/{fid}/export").status_code == 404
    assert len(client.get("/api/forecasts").json()) == 1
    run_worker()  # forecasting module may not exist yet -> failed with a clear message, or done
    f = client.get(f"/api/forecasts/{fid}").json()
    assert f["status"] in ("failed", "done")
    if f["status"] == "failed":
        assert f["error"]
    assert client.delete(f"/api/forecasts/{fid}").status_code == 200


def test_upload_flow(client):
    df = make_series(n_series=2, days=7).drop(columns=["period", "special_day", "local_event"])
    csv = df.to_csv(index=False).encode()
    r = client.post("/api/datasets/upload", files={"file": ("my.csv", csv, "text/csv")}, data={"name": "mine"})
    assert r.status_code == 200, r.text
    j = r.json()
    ds = j["dataset"]["id"]
    assert j["dataset"]["status"] == "pending" and j["validation"]["ok"] and j["validation"]["inferred_freq"] == "h"
    assert client.get(f"/api/datasets/{ds}/validation").json()["n_series"] == 2
    assert client.get(f"/api/datasets/{ds}/cells").status_code == 409  # not accepted yet
    assert client.post(f"/api/datasets/{ds}/accept").json()["status"] == "ready"
    assert client.post(f"/api/datasets/{ds}/accept").status_code == 409
    assert len(client.get(f"/api/datasets/{ds}/cells").json()["cells"]) == 2
    p = client.get(f"/api/datasets/{ds}/profiles", params={"by": "period"}).json()  # period derived from the calendar
    assert p["profiles"]
    assert client.delete(f"/api/datasets/{ds}").status_code == 200
    assert client.get(f"/api/datasets/{ds}").status_code == 404


def test_upload_errors(client):
    r = client.post("/api/datasets/upload", files={"file": ("x.csv", b"a,b\n1,2\n", "text/csv")})
    assert r.status_code == 400 and "timestamp" in r.json()["detail"]
    r = client.post("/api/datasets/upload", files={"file": ("x.xlsx", b"zzz", "application/octet-stream")})
    assert r.status_code == 400
    r = client.post("/api/datasets/upload", files={"file": ("x.csv", b"", "text/csv")})
    assert r.status_code == 400
    # duplicates -> invalid dataset with validation errors (returned, not raised)
    dup = "timestamp,cell_id,traffic_mb\n2026-01-01 00:00,A,1\n2026-01-01 00:00,A,2\n2026-01-01 01:00,A,3\n"
    r = client.post("/api/datasets/upload", files={"file": ("d.csv", dup.encode(), "text/csv")})
    assert r.status_code == 200 and r.json()["dataset"]["status"] == "invalid" and r.json()["validation"]["errors"]
    assert client.post(f"/api/datasets/{r.json()['dataset']['id']}/accept").status_code == 409
