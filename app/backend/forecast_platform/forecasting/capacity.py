"""Capacity planning: when does each cell run out of capacity, and what-if scenarios.

Method (all transparent, no model training):

1. Busy-hour load. Hourly cell load = traffic_mb x 8 / (capacity_mbps x 3600) (the 15-min cell_view is
   resampled to hourly first). For each cell and ISO week (Monday start) the **weekly p95 busy-hour
   load** W[c, w] = 95th percentile of the cell's hourly loads in that week. Weeks with less than 70%
   of their hours observed (partial first/last weeks, long outages) are dropped.
2. Seasonality removal. y[c, w] = ln W[c, w]. Within each area_type a pooled within-cell regression
       y[c, w] - mean_c(y) = b * (t[w] - mean t) + sum_k g_k * (x[w, k] - mean x_k) + e
   is fitted by least squares, where t is in months and x[w, k] is the share of hours of week w in
   period k (ramadan, summer, school_break) or on a holiday/eid day. The common trend term b is only
   there so that the period effects g_k are not confused with growth; it is not used afterwards.
   Adjusted ("normal-period") series: a[c, w] = y[c, w] - sum_k g_k x[w, k].
3. Robust per-cell trend. Theil-Sen on (t, a[c, .]) gives slope s (ln load per month), intercept i
   and the 80% confidence interval of the slope [s_lo, s_hi] (Sen / Kendall). Residual quantiles
   r10, r90 of a - (i + s t) give the level uncertainty.
4. Projection, week by week up to the horizon (dt = months after the last full week T):
       ln L50(dt) = i + s T + s dt + seas(dt) + ln F + ln(1 + G) dt / 12
       ln L90(dt) = ln L50 + (s_hi - s) dt + r90,   ln L10(dt) = ln L50 + (s_lo - s) dt + r10
   seas(dt) re-applies the period effects of the same ISO week one year earlier (so Ramadan, summer
   and holidays recur); F is the scenario multiplier (1 in the base case) and G the extra yearly
   subscriber growth of a scenario (0 in the base case).
5. Months to exhaustion = first projected week with L50 >= threshold (0 if the current p95 busy-hour
   load already is). Earliest / latest = first week with L90 / L10 >= threshold. `months_trend` is the
   closed-form trend-only crossing (ln thr - ln level - ln F) / (s + ln(1+G)/12), also beyond the horizon.

Capacity rule (README section 4): capacity_mbps = bandwidth_mhz x 7.5 (FDD bands 1, 3, 20) or x 5.5 (TDD 42).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.stats import theilslopes

ID, TS = "cell_id", "timestamp"
PERIOD_KEYS = ("ramadan", "summer", "school_break")
HOLIDAY_KEY = "holiday_or_eid"
MONTH_DAYS = 30.4375
MIN_WEEKS = 6
MIN_WEEK_COVERAGE = 0.7
EPS = 1e-4
FDD_MBPS_PER_MHZ, TDD_MBPS_PER_MHZ = 7.5, 5.5
CARRIER_MHZ = (10, 20)            # carrier sizes tried by the recommendation rules
SMALL_CELL_MHZ = 20               # band 42 small cell bandwidth
STEERING_MAX_RATIO = 1.25         # steering only for overloads up to 25% above the threshold


def mbps_per_mhz(band) -> float:
    return TDD_MBPS_PER_MHZ if str(band) == "42" else FDD_MBPS_PER_MHZ


# --------------------------------------------------------------------------- base aggregates

def weekly_busy_load(h: pd.DataFrame, step_seconds: float) -> tuple[pd.DataFrame, pd.DataFrame]:
    """h: timestamp, cell_id, load_pct [, period, special_day] at hourly (or coarser) resolution.

    Returns (weekly, shares): weekly = cell_id, week, p95_load, n_obs; shares = week -> regressors.
    """
    ts = pd.to_datetime(h[TS])
    week = ts.dt.to_period("W-SUN").dt.start_time
    d = pd.DataFrame({ID: h[ID].astype(str).to_numpy(), "week": week.to_numpy(),
                      "load": h["load_pct"].to_numpy(float)})
    expected = 7 * 86400 / step_seconds
    g = d.groupby([ID, "week"])["load"]
    weekly = pd.DataFrame({"p95_load": g.quantile(0.95), "n_obs": g.count()}).reset_index()
    weekly = weekly[weekly["n_obs"] >= MIN_WEEK_COVERAGE * expected]
    weekly = weekly[np.isfinite(weekly["p95_load"])].reset_index(drop=True)

    # period shares per week (identical across cells: use the share over all rows of the week)
    sh = pd.DataFrame({"week": week.to_numpy()})
    if "period" in h:
        p = h["period"].astype(str).to_numpy()
        for k in PERIOD_KEYS:
            sh[k] = (p == k).astype(float)
    if "special_day" in h:
        sd = h["special_day"].astype(str).to_numpy()
        sh[HOLIDAY_KEY] = np.isin(sd, ["holiday", "eid"]).astype(float)
    shares = sh.groupby("week").mean() if sh.shape[1] > 1 else pd.DataFrame(index=pd.Index(sorted(week.unique()), name="week"))
    return weekly, shares


@dataclass
class CapacityFit:
    """Per-cell trend fit plus everything needed to project (arrays aligned with `cells`)."""
    cells: pd.DataFrame                 # static info, one row per fitted cell (index = position)
    t_last: float                       # months since first week, last full week
    last_week: pd.Timestamp
    first_week: pd.Timestamp
    n_weeks: int
    slope: np.ndarray                   # ln load / month
    slope_lo: np.ndarray
    slope_hi: np.ndarray
    level: np.ndarray                   # ln load (normal-period) at t_last
    r10: np.ndarray
    r90: np.ndarray
    current: np.ndarray                 # p95 busy-hour load over the last 4 weeks
    gamma: dict[str, dict[str, float]]  # area -> regressor -> ln effect
    regressors: list[str]
    shares_by_isoweek: pd.DataFrame     # iso week number -> regressor shares
    history: dict[str, pd.DataFrame] = field(default_factory=dict)  # cell -> week, p95, adjusted, fitted
    notes: list[str] = field(default_factory=list)


def _area_of(cells: pd.DataFrame) -> pd.Series:
    if "area_type" in cells:
        return cells.set_index(ID)["area_type"].astype(str)
    return pd.Series("all", index=cells[ID])


def fit_capacity(h: pd.DataFrame, static: pd.DataFrame, step_seconds: float) -> CapacityFit:
    weekly, shares = weekly_busy_load(h, step_seconds)
    if weekly.empty or weekly["week"].nunique() < MIN_WEEKS:
        raise ValueError(f"capacity planning needs at least {MIN_WEEKS} full weeks of history "
                         f"(found {weekly['week'].nunique() if len(weekly) else 0})")
    first = weekly["week"].min()
    weekly["t"] = (weekly["week"] - first).dt.days / MONTH_DAYS
    weekly["y"] = np.log(np.clip(weekly["p95_load"].to_numpy(float), EPS, None))
    regs = [k for k in shares.columns if shares[k].var() > 1e-6]
    X = shares.reindex(weekly["week"])[regs].to_numpy(float) if regs else np.zeros((len(weekly), 0))

    static = static.copy()
    static[ID] = static[ID].astype(str)
    area = _area_of(static)
    weekly["area"] = weekly[ID].map(area).fillna("all").to_numpy()

    gamma: dict[str, dict[str, float]] = {}
    seas = np.zeros(len(weekly))
    for a, idx in weekly.groupby("area").indices.items():
        sub = weekly.iloc[idx]
        if not regs:
            gamma[a] = {}
            continue
        # within-cell demeaning
        yd = sub["y"] - sub.groupby(ID)["y"].transform("mean")
        td = sub["t"] - sub.groupby(ID)["t"].transform("mean")
        Xa = pd.DataFrame(X[idx], columns=regs, index=sub.index)
        Xd = Xa - Xa.groupby(sub[ID]).transform("mean")
        A = np.column_stack([td.to_numpy(), Xd.to_numpy()])
        lam = 1e-3 * len(sub)        # light ridge for stability when a period is barely observed
        coef = np.linalg.solve(A.T @ A + lam * np.eye(A.shape[1]), A.T @ yd.to_numpy())
        g = np.clip(coef[1:], -1.5, 1.5)
        gamma[a] = {k: float(v) for k, v in zip(regs, g)}
        seas[idx] = X[idx] @ g
    weekly["adj"] = weekly["y"] - seas
    weekly["seas"] = seas

    t_last = float(weekly["t"].max())
    last_week = weekly["week"].max()
    end4 = last_week - pd.Timedelta(days=21)
    m4 = (pd.to_datetime(h[TS]) >= end4).to_numpy()
    recent = pd.Series(h["load_pct"].to_numpy(float)[m4]).groupby(h[ID].astype(str).to_numpy()[m4]).quantile(0.95)

    rows, out = [], {k: [] for k in ("slope", "slope_lo", "slope_hi", "level", "r10", "r90", "current")}
    history: dict[str, pd.DataFrame] = {}
    notes: list[str] = []
    skipped = []
    for cid, sub in weekly.groupby(ID, sort=True):
        if len(sub) < MIN_WEEKS:
            skipped.append(cid)
            continue
        t, a = sub["t"].to_numpy(float), sub["adj"].to_numpy(float)
        s, i, lo, hi = theilslopes(a, t, alpha=0.8)
        res = a - (i + s * t)
        out["slope"].append(s)
        out["slope_lo"].append(min(lo, s))
        out["slope_hi"].append(max(hi, s))
        out["level"].append(i + s * t_last)
        out["r10"].append(min(float(np.quantile(res, 0.1)), 0.0))
        out["r90"].append(max(float(np.quantile(res, 0.9)), 0.0))
        cur = recent.get(cid, np.nan)
        out["current"].append(float(cur) if np.isfinite(cur) else float(sub["p95_load"].iloc[-4:].mean()))
        rows.append(cid)
        history[cid] = pd.DataFrame({"week": sub["week"].to_numpy(), "p95_load": sub["p95_load"].to_numpy(float),
                                     "adjusted": np.exp(a), "fitted": np.exp(i + s * t + sub["seas"].to_numpy())})
    if skipped:
        notes.append(f"{len(skipped)} cell(s) skipped: fewer than {MIN_WEEKS} usable weeks")

    cells = static.set_index(ID).reindex(rows).reset_index()
    if "capacity_mbps" not in cells:
        raise ValueError("cells have no capacity_mbps (need band + bandwidth_mhz or capacity_mbps)")
    cells["area_type"] = cells[ID].map(area).fillna("all").to_numpy() if "area_type" not in cells else cells["area_type"].astype(str)

    iso = shares.copy()
    iso["iso"] = iso.index.isocalendar().week.to_numpy() if len(iso) else []
    by_iso = iso.groupby("iso")[regs].mean() if regs else pd.DataFrame(index=pd.Index([], name="iso"))

    return CapacityFit(cells=cells, t_last=t_last, last_week=last_week, first_week=first,
                       n_weeks=int(weekly["week"].nunique()),
                       **{k: np.asarray(v, float) for k, v in out.items()},
                       gamma=gamma, regressors=regs, shares_by_isoweek=by_iso, history=history, notes=notes)


# --------------------------------------------------------------------------- projection

@dataclass
class Projection:
    weeks: pd.DatetimeIndex     # future week starts
    dt: np.ndarray              # months after the last full week
    p10: np.ndarray             # cells x weeks (linear load)
    p50: np.ndarray
    p90: np.ndarray
    months: np.ndarray          # first crossing of p50 (nan = not within horizon)
    earliest: np.ndarray        # first crossing of p90
    latest: np.ndarray          # first crossing of p10
    months_trend: np.ndarray    # closed-form trend-only crossing (inf = never)
    now: np.ndarray             # current p95 busy-hour load x factor


def _future_seasonal(fit: CapacityFit, weeks: pd.DatetimeIndex) -> np.ndarray:
    """cells x weeks seasonal ln-effect, re-using last year's period shares of the same ISO week."""
    n = len(fit.cells)
    if not fit.regressors or fit.shares_by_isoweek.empty:
        return np.zeros((n, len(weeks)))
    isow = weeks.isocalendar().week.to_numpy()
    sh = fit.shares_by_isoweek.reindex(isow).fillna(0.0).to_numpy(float)        # weeks x regs
    G = np.array([[fit.gamma.get(a, {}).get(k, 0.0) for k in fit.regressors]
                  for a in fit.cells["area_type"].astype(str)])                 # cells x regs
    return G @ sh.T


def project(fit: CapacityFit, threshold: float, horizon_months: float,
            factor: np.ndarray | float = 1.0, extra_growth_year: float = 0.0) -> Projection:
    n_w = max(1, int(np.ceil(horizon_months * MONTH_DAYS / 7)))
    weeks = pd.date_range(fit.last_week + pd.Timedelta(days=7), periods=n_w, freq="7D")
    dt = (weeks - fit.last_week).days.to_numpy(float) / MONTH_DAYS
    f = np.broadcast_to(np.asarray(factor, float), fit.slope.shape)
    lf = np.log(np.clip(f, EPS, None))[:, None]
    g = np.log1p(max(extra_growth_year, -0.99)) / 12
    seas = _future_seasonal(fit, weeks)
    base = fit.level[:, None] + lf + (fit.slope[:, None] + g) * dt[None, :] + seas
    p50 = base
    p90 = base + (fit.slope_hi - fit.slope)[:, None] * dt[None, :] + fit.r90[:, None]
    p10 = base + (fit.slope_lo - fit.slope)[:, None] * dt[None, :] + fit.r10[:, None]
    lthr = np.log(threshold)
    now = fit.current * f

    def first_cross(m: np.ndarray) -> np.ndarray:
        hit = m >= lthr
        any_ = hit.any(axis=1)
        k = hit.argmax(axis=1)
        res = np.where(any_, dt[k], np.nan)
        return np.where(now >= threshold, 0.0, res)

    rate = fit.slope + g
    with np.errstate(divide="ignore", invalid="ignore"):
        mt = (lthr - fit.level - lf[:, 0]) / rate
    mt = np.where(now >= threshold, 0.0, np.where(rate > 1e-9, np.maximum(mt, 0.0), np.inf))
    return Projection(weeks=weeks, dt=dt, p10=np.exp(p10), p50=np.exp(p50), p90=np.exp(p90),
                      months=first_cross(p50), earliest=first_cross(p90), latest=first_cross(p10),
                      months_trend=mt, now=now)


def months_within(m: np.ndarray, limit: float) -> np.ndarray:
    return np.isfinite(m) & (m <= limit)


# --------------------------------------------------------------------------- scenario + recommendations

@dataclass
class Scenario:
    threshold: float = 0.8
    horizon_months: float = 12.0
    subscriber_growth_pct_year: float = 0.0     # extra growth on top of each cell's fitted trend
    subscriber_weight: float = 1.0              # each simulated device = N real subscribers (UI knob only)
    event_uplift_pct: float = 0.0
    event_cells: list[str] = field(default_factory=list)
    weather_uplift_pct: float = 0.0             # heat wave / rain, applied to every busy hour (stress test)
    extra_bandwidth_mhz: float = 0.0
    upgrade_mode: str = "none"                  # none | at_risk | all | selected
    upgrade_cells: list[str] = field(default_factory=list)


def demand_factor(fit: CapacityFit, sc: Scenario) -> np.ndarray:
    ids = fit.cells[ID].astype(str).to_numpy()
    f = np.full(len(ids), float(sc.subscriber_weight))
    f *= 1 + sc.weather_uplift_pct / 100
    if sc.event_uplift_pct and sc.event_cells:
        f = np.where(np.isin(ids, list(sc.event_cells)), f * (1 + sc.event_uplift_pct / 100), f)
    return f


def recommend(cells: pd.DataFrame, peak: np.ndarray, months: np.ndarray, threshold: float,
              horizon: float) -> list[dict]:
    """One action per cell from its projected peak load (fraction of its scenario capacity) over the horizon.

    Rules, in order (cheapest first):
      ok        peak < threshold.
      steering  peak <= 1.25 x threshold and co-sited cells (same site_id) have enough spare capacity
                below the threshold to absorb the excess (peak - thr) x capacity Mbps.
      carrier   the smallest 10 or 20 MHz carrier of the same duplex type that brings the peak under the
                threshold (FDD +7.5 Mbps/MHz, band 42 +5.5 Mbps/MHz).
      small_cell  N band 42 small cells of 20 MHz (+110 Mbps each) for urban, suburban and campus cells;
                rural cells get N 20 MHz carriers instead (wide area, low band).
    """
    cap = cells["capacity_mbps"].to_numpy(float)
    site = cells["site_id"].astype(str).to_numpy() if "site_id" in cells else cells[ID].astype(str).to_numpy()
    band = cells["band"].astype(str).to_numpy() if "band" in cells else np.array(["3"] * len(cells))
    area = cells["area_type"].astype(str).to_numpy()
    ids = cells[ID].astype(str).to_numpy()
    spare = np.clip(threshold - peak, 0, None) * cap          # Mbps each cell could take before the threshold
    out = []
    for j in range(len(cells)):
        need_cap = peak[j] * cap[j] / threshold                # capacity that keeps the peak at the threshold
        excess = max(need_cap - cap[j], 0.0)
        urgency = months[j]
        base = {"cell_id": ids[j], "months_to_threshold": None if not np.isfinite(urgency) else float(urgency),
                "required_capacity_mbps": float(need_cap), "extra_capacity_needed_mbps": float(excess)}
        if peak[j] < threshold:
            out.append({**base, "action": "ok", "detail": f"peak {peak[j]:.0%} stays below {threshold:.0%} within {horizon:g} months"})
            continue
        mates = np.flatnonzero((site == site[j]) & (ids != ids[j]))
        mate_spare = float(spare[mates].sum()) if len(mates) else 0.0
        over_mbps = (peak[j] - threshold) * cap[j]
        if peak[j] <= STEERING_MAX_RATIO * threshold and mate_spare >= over_mbps and len(mates):
            names = ", ".join(ids[m] for m in mates if spare[m] > 0)
            out.append({**base, "action": "steering",
                        "detail": f"steer {over_mbps:.0f} Mbps of busy-hour traffic to co-sited {names} "
                                  f"({mate_spare:.0f} Mbps spare below {threshold:.0%})"})
            continue
        per = mbps_per_mhz(band[j])
        done = False
        for mhz in CARRIER_MHZ:
            if cap[j] + mhz * per >= need_cap:
                kind = "band 42 TDD" if band[j] == "42" else "FDD"
                out.append({**base, "action": "carrier",
                            "detail": f"add a {mhz} MHz {kind} carrier (+{mhz * per:.0f} Mbps): peak "
                                      f"{peak[j]:.0%} -> {peak[j] * cap[j] / (cap[j] + mhz * per):.0%}"})
                done = True
                break
        if done:
            continue
        if area[j] == "rural":
            add = 20 * FDD_MBPS_PER_MHZ
            n = int(np.ceil(excess / add))
            out.append({**base, "action": "carrier",
                        "detail": f"add {n} x 20 MHz low-band carrier(s) (+{n * add:.0f} Mbps): peak "
                                  f"{peak[j]:.0%} -> {peak[j] * cap[j] / (cap[j] + n * add):.0%}"})
            continue
        add = SMALL_CELL_MHZ * TDD_MBPS_PER_MHZ
        n = int(np.ceil(excess / add))
        out.append({**base, "action": "small_cell",
                    "detail": f"deploy {n} band 42 small cell(s) of {SMALL_CELL_MHZ} MHz (+{n * add:.0f} Mbps offload): "
                              f"peak {peak[j]:.0%} -> {peak[j] * cap[j] / (cap[j] + n * add):.0%}"})
    return out


def histogram(values: np.ndarray, step: float = 0.05, top: float = 1.2) -> list[int]:
    v = np.asarray(values, float)
    v = v[np.isfinite(v)]
    edges = np.arange(0, top + 1e-9, step)
    idx = np.minimum((v / step).astype(int), len(edges) - 1)
    return np.bincount(idx, minlength=len(edges)).astype(int).tolist()
