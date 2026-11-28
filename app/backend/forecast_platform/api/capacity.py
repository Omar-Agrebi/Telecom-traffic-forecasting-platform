"""Capacity planning endpoints (method in forecasting/capacity.py).

GET  /api/datasets/{id}/capacity                     exhaustion forecast per cell + KPIs + area summary
GET  /api/datasets/{id}/capacity/cells/{cell_id}     history + projection fan for one cell
POST /api/datasets/{id}/capacity/scenario            what-if simulator + recommended actions

The trend fit is computed once per dataset file (cached by mtime); projections and scenarios are
closed-form on ~100 cells x ~100 weeks, so they take milliseconds.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from ..data import loaders
from ..forecasting import capacity as cap
from .util import bad, clean, ready_meta, result_cache

router = APIRouter(tags=["capacity"])
ID, TS = loaders.ID, loaders.TS

ASSUMPTIONS = [
    "Busy-hour load = hourly traffic_mb x 8 / (capacity_mbps x 3600); the weekly p95 of it is the planning metric.",
    "capacity_mbps = bandwidth_mhz x 7.5 for FDD bands (1, 3, 20) and x 5.5 for TDD band 42 (README section 4).",
    ("Seasonal effects (Ramadan, summer, school break, holidays) are removed before the trend fit and "
    "re-applied to the projection using the same ISO week one year earlier (religious dates move about 11 days "
    "earlier each year, which this ignores)."),
    ("Per-cell growth = Theil-Sen slope of the deseasonalised log load; the band uses its 80% confidence interval "
    "plus the 10-90% residual spread."),
    "Loads are demand loads: a value above 100% means demand exceeds capacity (served traffic would saturate).",
]


def _stamp(meta: dict) -> int:
    try:
        return loaders.series_path(meta).stat().st_mtime_ns
    except OSError:
        return 0


def _hourly_load(ds_id: str, meta: dict) -> tuple[pd.DataFrame, float, list[str]]:
    sec = float(meta.get("base_freq_seconds", 900))
    num, cat = set(meta.get("numeric_columns", [])), set(meta.get("categorical_columns", []))
    want = [c for c in ("load_pct", "traffic_mb") if c in num] + [c for c in ("period", "special_day") if c in cat]
    if not {"load_pct", "traffic_mb"} & set(want):
        raise ValueError("capacity planning needs a load_pct or traffic_mb column")
    notes: list[str] = []
    if sec < 3600:
        h, step = loaders.load_series(ds_id, "h", columns=want), 3600.0
    else:
        h, step = loaders.load_series(ds_id, None, columns=want), sec
        if sec > 3600:
            notes.append("dataset is coarser than hourly: the planning metric is the p95 of daily load, not busy hour")
    if "load_pct" not in h:
        cells = loaders.load_cells(ds_id)
        if cells is None or "capacity_mbps" not in cells:
            raise ValueError("capacity planning needs load_pct or cells with capacity_mbps")
        c = h[ID].astype(str).map(cells.set_index(ID)["capacity_mbps"]).to_numpy(float)
        h["load_pct"] = h["traffic_mb"].to_numpy(float) * 8 / (c * step)
    return h, step, notes


def get_fit(ds_id: str) -> cap.CapacityFit:
    meta = ready_meta(ds_id)

    def build():
        static = loaders.load_cells(ds_id)
        if static is None:
            raise ValueError("capacity planning needs the cells table (band, bandwidth_mhz / capacity_mbps)")
        h, step, notes = _hourly_load(ds_id, meta)
        fit = cap.fit_capacity(h, static, step)
        fit.notes.extend(notes)
        return fit

    return result_cache.get((f"{ds_id}|capacity_fit", _stamp(meta)), build)


def _num(x) -> float | None:
    if x is None:
        return None
    x = float(x)
    return x if np.isfinite(x) else None


def _status(now: float, months: float, thr: float) -> str:
    if now >= thr:
        return "over"
    if np.isfinite(months) and months <= 6:
        return "risk6"
    if np.isfinite(months) and months <= 12:
        return "risk12"
    if np.isfinite(months):
        return "risk_h"
    return "ok"


def _static(fit: cap.CapacityFit, j: int) -> dict:
    r = fit.cells.iloc[j]
    keep = ("site_id", "band", "bandwidth_mhz", "capacity_mbps", "area_type", "lat", "lon")
    return {k: (r[k].item() if hasattr(r[k], "item") else r[k]) for k in keep if k in fit.cells}


def _median_months(m: np.ndarray, horizon: float) -> float | None:
    """Median over all cells, with cells not crossing within the horizon counted as +inf (None if > horizon)."""
    v = np.where(np.isfinite(m), m, np.inf)
    med = float(np.median(v)) if len(v) else np.inf
    return med if np.isfinite(med) and med <= horizon else None


def compute_capacity(ds_id: str, threshold: float, horizon: float) -> dict:
    fit = get_fit(ds_id)
    p = cap.project(fit, threshold, horizon)
    n = len(fit.cells)
    i12 = min(int(np.searchsorted(p.dt, 12.0)), len(p.dt) - 1)
    peak = p.p50.max(axis=1)
    rows = []
    for j in range(n):
        rows.append({
            "cell_id": str(fit.cells[ID].iloc[j]), **_static(fit, j),
            "current_p95_load": _num(p.now[j]),
            "level_now": _num(np.exp(fit.level[j])),
            "growth_pct_month": _num(np.expm1(fit.slope[j]) * 100),
            "growth_lo_pct_month": _num(np.expm1(fit.slope_lo[j]) * 100),
            "growth_hi_pct_month": _num(np.expm1(fit.slope_hi[j]) * 100),
            "months_to_threshold": _num(p.months[j]),
            "months_earliest": _num(p.earliest[j]),
            "months_latest": _num(p.latest[j]),
            "months_trend": _num(p.months_trend[j]) if p.months_trend[j] < 600 else None,
            "load_12m": _num(p.p50[j, i12]) if horizon >= 12 else None,
            "peak_load_horizon": _num(peak[j]),
            "peak_p90_horizon": _num(p.p90[j].max()),
            "status": _status(p.now[j], p.months[j], threshold),
        })
    # time to exhaustion first (nan last), then trend-only months, then current load
    rows.sort(key=lambda r: (r["months_to_threshold"] if r["months_to_threshold"] is not None else 1e9,
                             r["months_trend"] if r["months_trend"] is not None else 1e9, -(r["current_p95_load"] or 0)))
    at6 = cap.months_within(p.months, 6)
    at12 = cap.months_within(p.months, 12)
    worst = rows[0] if rows else None
    area = fit.cells["area_type"].astype(str).to_numpy()
    areas = []
    for a in sorted(set(area)):
        m = area == a
        areas.append({"area_type": a, "n_cells": int(m.sum()),
                      "median_current_load": _num(np.median(p.now[m])),
                      "max_current_load": _num(np.max(p.now[m])),
                      "median_growth_pct_month": _num(np.median(np.expm1(fit.slope[m]) * 100)),
                      "cells_over_now": int((p.now[m] >= threshold).sum()),
                      "cells_at_risk_6m": int(at6[m].sum()), "cells_at_risk_12m": int(at12[m].sum()),
                      "cells_at_risk_horizon": int(np.isfinite(p.months[m]).sum()),
                      "median_months": _median_months(p.months[m], horizon)})
    seasonal = {a: {k: float(np.expm1(v) * 100) for k, v in g.items()} for a, g in fit.gamma.items()}
    return clean({
        "dataset_id": ds_id, "threshold": threshold, "horizon_months": horizon,
        "history": {"first_week": fit.first_week.strftime("%Y-%m-%d"), "last_week": fit.last_week.strftime("%Y-%m-%d"),
                    "n_weeks": fit.n_weeks},
        "kpis": {
            "n_cells": n,
            "cells_over_now": int((p.now >= threshold).sum()),
            "cells_at_risk_6m": int(at6.sum()),
            "cells_at_risk_12m": int(at12.sum()),
            "cells_at_risk_horizon": int(np.isfinite(p.months).sum()),
            "median_months": _median_months(p.months, horizon),
            "median_months_trend": _num(np.median(p.months_trend)) if np.isfinite(np.median(p.months_trend)) else None,
            "worst_cell": worst and {k: worst[k] for k in ("cell_id", "area_type", "months_to_threshold", "months_trend",
                                                          "current_p95_load", "growth_pct_month") if k in worst},
            "network_p95_load": _num(np.quantile(p.now, 0.95)),
            "median_growth_pct_month": _num(np.median(np.expm1(fit.slope) * 100)),
            "max_current_load": _num(np.max(p.now)),
        },
        "cells": rows, "areas": areas, "seasonal_effects_pct": seasonal,
        "assumptions": ASSUMPTIONS, "notes": fit.notes,
        "method": "weekly p95 busy-hour load, calendar-period effects removed per area_type, Theil-Sen trend per cell",
    })


@router.get("/datasets/{ds_id}/capacity")
def capacity(ds_id: str, threshold: float = Query(0.8, gt=0, le=2), horizon_months: int = Query(24, ge=1, le=36)):
    meta = ready_meta(ds_id)
    return result_cache.get((f"{ds_id}|capacity|{threshold:.4f}|{horizon_months}", _stamp(meta)),
                            lambda: compute_capacity(ds_id, threshold, float(horizon_months)))


def _cell_index(fit: cap.CapacityFit, cell_id: str) -> int:
    ids = fit.cells[ID].astype(str).tolist()
    if cell_id not in ids:
        bad(f"cell not found or not enough history: {cell_id}", 404)
    return ids.index(cell_id)


@router.get("/datasets/{ds_id}/capacity/cells/{cell_id}")
def capacity_cell(ds_id: str, cell_id: str, threshold: float = Query(0.8, gt=0, le=2),
                  horizon_months: int = Query(24, ge=1, le=36),
                  factor: float = Query(1.0, gt=0, le=1000, description="scenario demand multiplier for this cell"),
                  extra_growth_pct_year: float = Query(0.0, ge=-90, le=500)):
    fit = get_fit(ds_id)
    j = _cell_index(fit, cell_id)
    p = cap.project(fit, threshold, float(horizon_months), factor=factor, extra_growth_year=extra_growth_pct_year / 100)
    hist = fit.history[cell_id]
    return clean({
        "cell_id": cell_id, **_static(fit, j), "threshold": threshold, "factor": factor,
        "extra_growth_pct_year": extra_growth_pct_year,
        "history": {"week": hist["week"].dt.strftime("%Y-%m-%d").tolist(),
                    "p95_load": np.round(hist["p95_load"].to_numpy(float) * factor, 5).tolist(),
                    "adjusted": np.round(hist["adjusted"].to_numpy(float) * factor, 5).tolist(),
                    "fitted": np.round(hist["fitted"].to_numpy(float) * factor, 5).tolist()},
        "projection": {"week": p.weeks.strftime("%Y-%m-%d").tolist(),
                       "p10": np.round(p.p10[j], 5).tolist(), "p50": np.round(p.p50[j], 5).tolist(),
                       "p90": np.round(p.p90[j], 5).tolist()},
        "current_p95_load": _num(p.now[j]),
        "growth_pct_month": _num(np.expm1(fit.slope[j]) * 100),
        "growth_ci_pct_month": [_num(np.expm1(fit.slope_lo[j]) * 100), _num(np.expm1(fit.slope_hi[j]) * 100)],
        "months_to_threshold": _num(p.months[j]), "months_earliest": _num(p.earliest[j]),
        "months_latest": _num(p.latest[j]),
        "months_trend": _num(p.months_trend[j]) if p.months_trend[j] < 600 else None,
    })


class ScenarioIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    threshold: float = Field(0.8, gt=0, le=2)
    horizon_months: float = Field(12, ge=1, le=36)
    subscriber_growth_pct_year: float = Field(0, ge=-90, le=500, description="extra growth on top of the fitted trend")
    subscriber_weight: float = Field(1, gt=0, le=1000, description="real subscribers per simulated device (UI knob only)")
    event_uplift_pct: float = Field(0, ge=0, le=300)
    event_cells: list[str] = []
    weather_uplift_pct: float = Field(0, ge=0, le=100)
    extra_bandwidth_mhz: float = Field(0, ge=0, le=100)
    upgrade_mode: str = Field("none", pattern="^(none|at_risk|all|selected)$")
    upgrade_cells: list[str] = []


def run_scenario(ds_id: str, body: ScenarioIn) -> dict:
    fit = get_fit(ds_id)
    sc = cap.Scenario(**body.model_dump())
    thr, H = sc.threshold, float(sc.horizon_months)
    ids = fit.cells[ID].astype(str).to_numpy()
    cap0 = fit.cells["capacity_mbps"].to_numpy(float)
    bands = fit.cells["band"].astype(str).to_numpy() if "band" in fit.cells else np.array(["3"] * len(ids))
    unknown = sorted(set(sc.event_cells + sc.upgrade_cells) - set(ids))

    base = cap.project(fit, thr, H)
    demand = cap.demand_factor(fit, sc)
    pre = cap.project(fit, thr, H, factor=demand, extra_growth_year=sc.subscriber_growth_pct_year / 100)

    # extra bandwidth on the chosen cells: capacity grows, so load shrinks by cap0 / cap1
    if sc.extra_bandwidth_mhz > 0 and sc.upgrade_mode != "none":
        if sc.upgrade_mode == "all":
            up = np.ones(len(ids), bool)
        elif sc.upgrade_mode == "at_risk":
            up = np.isfinite(pre.months)
        else:
            up = np.isin(ids, sc.upgrade_cells)
    else:
        up = np.zeros(len(ids), bool)
    per = np.where(bands == "42", cap.TDD_MBPS_PER_MHZ, cap.FDD_MBPS_PER_MHZ)
    cap1 = cap0 + np.where(up, sc.extra_bandwidth_mhz * per, 0.0)
    factor = demand * cap0 / cap1
    scn = cap.project(fit, thr, H, factor=factor, extra_growth_year=sc.subscriber_growth_pct_year / 100)

    base_peak, scn_peak = base.p50.max(axis=1), scn.p50.max(axis=1)
    # recommendations on the scenario capacity (cells table with the upgraded capacity)
    cells_s = fit.cells.copy()
    cells_s["capacity_mbps"] = cap1
    recs = cap.recommend(cells_s, scn_peak, scn.months, thr, H)
    rows = []
    for j, r in enumerate(recs):
        rows.append({**r, **{k: v for k, v in _static(fit, j).items() if k in ("site_id", "band", "area_type", "lat", "lon")},
                     "capacity_mbps": float(cap0[j]), "capacity_after_mbps": float(cap1[j]), "upgraded": bool(up[j]),
                     "factor": float(factor[j]), "demand_factor": float(demand[j]),
                     "base_now": _num(base.now[j]), "scenario_now": _num(scn.now[j]),
                     "base_peak_horizon": _num(base_peak[j]), "scenario_peak_horizon": _num(scn_peak[j]),
                     "months_base": _num(base.months[j]),
                     "months_earliest": _num(scn.earliest[j]), "months_latest": _num(scn.latest[j])})
    order = {"small_cell": 0, "carrier": 1, "steering": 2, "ok": 3}
    rows.sort(key=lambda r: (order[r["action"]], r["months_to_threshold"] if r["months_to_threshold"] is not None else 1e9,
                             -(r["scenario_peak_horizon"] or 0)))

    def summ(p: cap.Projection, peak: np.ndarray) -> dict:
        return {"cells_over_now": int((p.now >= thr).sum()), "cells_over_horizon": int((peak >= thr).sum()),
                "cells_at_risk_6m": int(cap.months_within(p.months, 6).sum()),
                "cells_at_risk_12m": int(cap.months_within(p.months, 12).sum()),
                "median_months": _median_months(p.months, H),
                "p95_load_now": _num(np.quantile(p.now, 0.95)), "p95_peak_horizon": _num(np.quantile(peak, 0.95)),
                "max_peak_horizon": _num(peak.max())}

    actions = {k: int(sum(r["action"] == k for r in rows)) for k in order}
    step, top = 0.05, 1.5
    return clean({
        "dataset_id": ds_id, "params": body.model_dump(), "unknown_cells": unknown,
        "summary": {"base": summ(base, base_peak), "scenario": summ(scn, scn_peak),
                    "cells_needing_upgrade": int(sum(r["action"] != "ok" for r in rows)),
                    "cells_upgraded": int(up.sum()), "added_capacity_mbps": float((cap1 - cap0).sum())},
        "actions": actions,
        "distribution": {"step": step, "top": top,
                         "bins": [round(x, 4) for x in np.arange(0, top + 1e-9, step)],
                         "base_now": cap.histogram(base.now, step, top),
                         "scenario_now": cap.histogram(scn.now, step, top),
                         "scenario_peak_horizon": cap.histogram(scn_peak, step, top)},
        "cells": rows,
        "rules": [
            "ok: projected peak (median band) stays below the threshold over the planning horizon.",
            (f"steering: peak at most {cap.STEERING_MAX_RATIO:.2f} x threshold and co-sited cells have enough spare "
            "capacity below the threshold to absorb the excess."),
            ("carrier: the smallest 10 or 20 MHz carrier of the same duplex type that brings the peak under the "
            "threshold (FDD +7.5 Mbps/MHz, band 42 +5.5 Mbps/MHz)."),
            ("small_cell: otherwise N band 42 small cells of 20 MHz (+110 Mbps each); rural cells get N 20 MHz "
            "low-band carriers instead."),
        ],
        "notes": [("subscriber_weight is a simulation knob of this page only; it is not a dataset column "
                  "(still an open project decision).")] + fit.notes,
    })


@router.post("/datasets/{ds_id}/capacity/scenario")
def capacity_scenario(ds_id: str, body: ScenarioIn):
    ready_meta(ds_id)
    return run_scenario(ds_id, body)
