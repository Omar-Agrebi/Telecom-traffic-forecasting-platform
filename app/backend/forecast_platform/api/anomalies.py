"""Anomaly-detection lab: GET /api/datasets/{id}/anomalies/{summary,detections,series}.

The detectors and the scoring live in `evaluation/anomaly.py`. The expensive part (scores for all cells and
detectors on the hourly series) is computed once per dataset and kept in a small in-memory LRU.
"""
from __future__ import annotations

import threading

import numpy as np
import pandas as pd
from fastapi import APIRouter, Query

from ..data import loaders
from ..evaluation import anomaly as an
from .util import LRU, bad, clean, ready_meta, result_cache

router = APIRouter(tags=["anomalies"])
_ctx_cache = LRU(2)
_lock = threading.Lock()


def _stamp(meta: dict) -> int:
    try:
        return loaders.series_path(meta).stat().st_mtime_ns
    except OSError:
        return 0


def _get_ctx(ds_id: str, meta: dict) -> an.Context:
    if not meta.get("ground_truth_dir"):
        bad("this dataset has no ground-truth files (anomalies.csv / outages.csv), so detectors cannot be scored", 404)
    tgt = meta.get("default_target") or "traffic_mb"

    def build() -> an.Context:
        sec = meta.get("base_freq_seconds", 3600)
        df = loaders.load_series(ds_id, "h" if sec < 3600 else None, columns=[tgt] + [c for c in ("special_day", "period") if c in meta.get("categorical_columns", [])])
        truth = {n: loaders.load_ground_truth(ds_id, n) for n in ("anomalies", "outages", "events")}
        if truth["anomalies"] is None:
            bad("anomalies.csv not found in the ground-truth folder", 404)
        if df["timestamp"].nunique() < an.WARMUP + 2 * 24 * 14:
            bad("series too short for anomaly detection (needs at least 4 weeks of history plus 4 weeks)", 409)
        fine = None
        try:
            fine = loaders.load_series(ds_id, None, columns=[tgt, "active_devices"] + [c for c in ("special_day", "period") if c in meta.get("categorical_columns", [])])
        except Exception:  # noqa: BLE001 - dataset without active_devices: the volume-per-device detectors are simply not offered
            fine = None
        return an.build_context(df, tgt, truth, fine=fine)

    key = (f"{ds_id}|anom_ctx", _stamp(meta))
    with _lock:
        return _ctx_cache.get(key, build)


def _thr(ctx: an.Context, det: str, threshold: float | None, summ: dict) -> float:
    return float(threshold) if threshold is not None else summ["detectors"][det]["threshold"]


def _det(ctx: an.Context, det: str) -> None:
    if det not in ctx.score:
        bad(f"unknown detector {det!r}; available: {sorted(ctx.score)}")


def _summary(ds_id: str, meta: dict) -> dict:
    def build():
        ctx = _get_ctx(ds_id, meta)
        s = an.summary(ctx)
        keep = ("threshold", "n_alerts", "tp", "fp", "explained", "precision", "precision_strict", "recall", "f1", "alerts_per_day")
        for d in s["detectors"].values():
            for k in ("sweep_train", "sweep_test"):
                d[k] = [{c: r[c] for c in keep} for r in d[k]]
        w, mid, T = an.split_hours(ctx)
        g = ctx.gt
        best = max(s["detectors"], key=lambda k: s["detectors"][k]["train"]["f1"] or 0.0)  # chosen on the first half, not on the test half
        return clean({"dataset_id": ds_id, "detectors": s["detectors"], "best": best,
                      "train_range": s["train_range"], "test_range": s["test_range"],
                      "outages": an.outage_eval(ctx),
                      "truth": {"anomalies": len(g["anomalies"]), "outages": len(g["outages"]), "events": len(g["events"]),
                                "anomalies_test": sum(1 for _, a, _ in g["anomalies"] if a >= mid),
                                "anomalies_train": sum(1 for _, a, _ in g["anomalies"] if w <= a < mid)},
                      "n_cells": len(ctx.cells), "grid": "hourly",
                      "method": {"warmup_hours": w, "lookback_weeks": an.LOOKBACK_WEEKS,
                                 "threshold_selection": "best F1 on the first half of the scored period; headline metrics on the second half",
                                 "match": "an alert run (one-hour gaps closed) overlapping a ground-truth anomaly window is a TP; a run on a known event "
                                          "(+/-1 h) or holiday/Eid day is 'explained' and excluded from precision (precision_strict counts it as FP)"}})
    return result_cache.get((f"{ds_id}|anom_summary", _stamp(meta)), build)


def warm(ds_id: str = "builtin") -> None:
    """Compute the context and summary in a daemon thread so the first visit to the lab is instant (errors are ignored)."""
    import os

    def run():
        try:
            if "PYTEST_CURRENT_TEST" in os.environ:
                return
            _summary(ds_id, loaders.read_meta(ds_id))
        except Exception:  # noqa: BLE001 - warming is best effort; the endpoint reports real errors
            pass

    threading.Thread(target=run, name="anomaly-warm", daemon=True).start()


@router.get("/datasets/{ds_id}/anomalies/summary")
def anomalies_summary(ds_id: str):
    meta = ready_meta(ds_id)
    return _summary(ds_id, meta)


@router.get("/datasets/{ds_id}/anomalies/detections")
def anomalies_detections(ds_id: str, detector: str = "seasonal_z", threshold: float | None = None,
                         label: str | None = Query(None, pattern="^(TP|FP|explained)$"), limit: int = Query(300, ge=1, le=2000)):
    meta = ready_meta(ds_id)
    ctx = _get_ctx(ds_id, meta)
    _det(ctx, detector)
    thr = _thr(ctx, detector, threshold, _summary(ds_id, meta))

    def build():
        return an.detections(ctx, detector, thr, limit=0)

    rows = result_cache.get((f"{ds_id}|anom_det|{detector}|{thr:.5f}", _stamp(meta)), build)
    counts = {k: sum(1 for r in rows if r["label"] == k) for k in ("TP", "FP", "explained")}
    if label:
        rows = [r for r in rows if r["label"] == label]
    return clean({"detector": detector, "threshold": thr, "range": [str(ctx.times[an.WARMUP]), str(ctx.times[-1])],
                  "counts": counts, "total": len(rows), "detections": rows[:limit]})


@router.get("/datasets/{ds_id}/anomalies/series")
def anomalies_series(ds_id: str, cell_id: str, detector: str = "seasonal_z", threshold: float | None = None,
                     start: str | None = None, end: str | None = None):
    meta = ready_meta(ds_id)
    ctx = _get_ctx(ds_id, meta)
    _det(ctx, detector)
    if cell_id not in ctx.cells:
        bad(f"unknown cell {cell_id!r}", 404)
    thr = _thr(ctx, detector, threshold, _summary(ds_id, meta))
    try:
        t0 = pd.Timestamp(start) if start else ctx.times[0]
        t1 = pd.Timestamp(end) if end else ctx.times[-1]
    except Exception:  # noqa: BLE001
        bad("start/end must be ISO timestamps")
    c = ctx.cells.index(cell_id)
    i0, i1 = int(ctx.times.searchsorted(t0)), int(ctx.times.searchsorted(t1, side="right"))
    sl = slice(i0, i1)
    bdet, k = (detector, thr) if detector in ("seasonal_z", "stl_like", "naive_ratio") else ("seasonal_z", 3.0)  # other detectors have no z band: show the seasonal z=3 band
    exp, hi = an.band(ctx, bdet, k)
    e_lo = np.expm1(ctx.expected[bdet][c, sl] - k * ctx.scale[bdet][c, sl])
    y = np.expm1(ctx.L[c, sl])
    r = an.classify(ctx, detector, thr, an.WARMUP, len(ctx.times))
    sel = r["c"] == c
    alerts = [{"start": str(ctx.times[a]), "end": str(ctx.times[b] + pd.Timedelta(hours=1)), "label": str(lab)}
              for a, b, lab in zip(r["a"][sel], r["b"][sel], r["label"][sel], strict=True) if b >= i0 and a < i1]

    def wins(ws):
        return [{"start": str(ctx.times[a]), "end": str(ctx.times[b] + pd.Timedelta(hours=1))} for cc, a, b in ws if cc == c and b >= i0 and a < i1]

    g = ctx.gt
    return clean({"cell_id": cell_id, "detector": detector, "threshold": thr,
                  "timestamps": [str(x) for x in ctx.times[sl]], "actual": y.round(3).tolist(),
                  "expected": exp[c, sl].round(3).tolist(), "upper": hi[c, sl].round(3).tolist(), "lower": np.maximum(e_lo, 0).round(3).tolist(),
                  "score": np.round(ctx.score[detector][c, sl], 3).tolist(),
                  "truth_anomalies": wins(g["anomalies"]), "truth_outages": wins(g["outages"]), "events": wins(g["events"]),
                  "alerts": alerts})
