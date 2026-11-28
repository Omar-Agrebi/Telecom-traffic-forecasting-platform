#!/usr/bin/env python
"""Synthetic mobile-traffic dataset generator

    python generate.py --preset pilot
    python generate.py --preset full
    python generate.py --cells N --devices N --start YYYY-MM-DD --months N --seed N --out data/

Grain of the main table: one device on one cell during one 15-minute bucket with traffic.
All simulation parameters live in PARAMS and are copied to config/run_<name>.json.
"""
import argparse
import datetime as dt
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import requests
import yaml

ROOT = Path(__file__).resolve().parent
BUCKET = 900

PRESETS = {
    "pilot": dict(cells=20, devices=2000, start="2026-02-01", months=2, out="data/pilot"),
    "full": dict(cells=100, devices=10000, start="2025-11-01", months=12, out="data"),
}

AREAS = ["urban", "suburban", "rural", "campus"]
DEVICE_TYPES = ["smartphone", "tablet", "router", "iot"]
SERVICES = ["video", "social", "web", "messaging", "gaming", "fwa_mixed", "telemetry"]
BANDS = ["1", "3", "20", "42"]
COVERAGE = ["none", "2G", "3G", "4G", "4G+", "5G"]
SPECIAL_DAYS = ["none", "holiday", "eid"]
PERIODS = ["normal", "ramadan", "summer", "school_break"]
EVENTS = ["none", "match", "concert", "festival", "other"]

DATASET_COLUMNS = [
    "timestamp", "session_id", "device_id", "device_type", "session_start", "session_end",
    "service_type", "dl_mb", "ul_mb", "active_sec", "avg_rate_mbps", "rsrp_dbm", "site_id",
    "cell_id", "band", "bandwidth_mhz", "capacity_mbps", "lat", "lon", "area_type",
    "zone_coverage", "zone_dl_mbps", "special_day", "period", "local_event",
    "temperature_c", "precip_mm"]
CELL_VIEW_COLUMNS = [
    "timestamp", "cell_id", "traffic_mb", "dl_mb", "ul_mb", "active_devices", "avg_rsrp_dbm",
    "load_pct", "special_day", "period", "local_event", "temperature_c", "precip_mm"]

PARAMS = {
    # devices and sessions
    "device_mix": {"smartphone": 0.78, "tablet": 0.06, "router": 0.05, "iot": 0.11},
    "area_demand": {"urban": 1.3, "suburban": 1.0, "rural": 0.6, "campus": 1.1},
    "band42_weight_non_router": 0.35,
    "sessions_per_day": {"smartphone": 8, "tablet": 2, "router": 6, "iot": 6},
    "work_cell_prob": 0.60, "work_hours": [9, 17], "travel_prob": 0.03,
    "handover_prob_commute": 0.12, "handover_prob_other": 0.03, "commute_hours": [7, 8, 17, 18],
    "campus_nonworkday_session_drop": 0.50,
    # services (6.3): rate Mbps, active share, uplink share, median minutes
    "services": {
        "video": [2.5, 0.80, 0.05, 12], "social": [1.0, 0.40, 0.15, 8], "web": [0.8, 0.30, 0.10, 4],
        "messaging": [0.1, 0.15, 0.50, 2], "gaming": [0.3, 0.70, 0.40, 20],
        "fwa_mixed": [5.0, 0.60, 0.10, 40], "telemetry": [0.02, 0.30, 0.80, 1]},
    "duration_sigma": 0.5, "duration_cap_min": 180, "rate_noise_sigma": 0.1,
    "active_uniform": [0.80, 1.15],
    "service_mix": {
        "smartphone": {"video": .15, "social": .35, "web": .20, "messaging": .25, "gaming": .05},
        "tablet": {"video": .50, "web": .30, "gaming": .20},
        "router": {"fwa_mixed": 1.0}, "iot": {"telemetry": 1.0}},
    "video_boost_evening": {"hours": [19, 20, 21, 22, 23], "factor": 1.3},
    "video_boost_ramadan_night": {"hours": [20, 21, 22, 23, 0, 1], "factor": 1.5},
    # radio
    "rsrp_base": {"urban": -88, "suburban": -94, "rural": -100, "campus": -90},
    "rsrp_cell_sigma": 1.5, "rsrp_band20_gain": 4.0, "rsrp_noise_sigma": 3.0,
    # effects (6.5), multiplicative on per-bucket traffic
    "growth_per_month": 0.01, "special_day_boost": [1.05, 1.10], "summer_urban_coastal": 1.10,
    "summer_campus": 0.40, "school_break_campus": 0.50, "rain_threshold_mm": 0.2, "rain_boost": 1.05,
    "hot_threshold_c": 32.0, "hot_hours": [12, 18], "hot_boost": 1.05,
    "coastal_lon_min": 10.27,
    "event_total_uplift": [0.30, 0.80], "event_hours": [3, 4], "venue_cells": [3, 5],
    "events_per_venue_month": [1, 3], "offseason_concert_prob": 0.10, "other_events_per_cell_month": 0.05,
    # imperfections (6.6)
    "outage_cell_day_rate": 0.003, "outage_hours": [1, 6],
    "anomaly_cell_day_rate": 0.001, "anomaly_hours": [1, 2], "anomaly_factor": [2.0, 3.0],
    # capacity and nPerf placeholders (5.1, 5.2)
    "capacity_per_mhz_fdd": 7.5, "capacity_per_mhz_tdd42": 5.5,
    "nperf_fallback": {"urban": ["4G+", 50], "suburban": ["4G", 30], "rural": ["4G", 15], "campus": ["4G+", 45]},
    "nperf_noise": 0.20,
    # relative session-start weight per hour (00..23); rural = shape ** rural_flatten
    "profiles": {
        "weekday": [.70, .40, .25, .20, .20, .35, .70, 1.2, 1.5, 1.5, 1.5, 1.55,
                    1.6, 1.5, 1.4, 1.4, 1.5, 1.65, 1.8, 2.0, 2.35, 2.55, 2.0, 1.2],
        "weekend": [1.2, .80, .50, .30, .20, .20, .30, .50, .80, 1.1, 1.35, 1.5,
                    1.55, 1.55, 1.65, 1.7, 1.75, 1.75, 1.8, 1.95, 2.2, 2.35, 2.05, 1.55],
        "ramadan": [1.9, 1.2, .55, .80, .75, .30, .30, .40, .60, .75, .85, .90,
                    .90, .85, .85, .85, .80, .70, .90, 1.9, 2.4, 2.8, 3.3, 2.5],
        "campus_weekday": [.30, .20, .10, .10, .10, .15, .35, .80, 1.5, 2.0, 2.2, 2.2,
                           1.9, 1.9, 2.1, 2.1, 1.9, 1.5, 1.2, 1.2, 1.3, 1.3, 1.0, .60]},
    "rural_flatten": 0.7,
    "summer_break_weekday_blend_weekend": 0.5, "summer_late_evening_factor": 1.15,
    "friday_dip": {"12": 0.92, "13": 0.85},
}


def log(msg, t0):
    print(f"[{time.time() - t0:7.1f}s] {msg}", flush=True)


# --------------------------------------------------------------------------- calendar
def load_calendar(days):
    """Return per-day codes for special_day and period, plus weekend flags."""
    path = ROOT / "config" / "calendar.yaml"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(DEFAULT_CALENDAR, encoding="utf-8")
    cal = yaml.safe_load(path.read_text(encoding="utf-8"))

    def to_date(x):
        return x if isinstance(x, dt.date) else dt.date.fromisoformat(str(x))

    holiday = {to_date(d) for d in cal["special_days"].get("holiday", [])}
    eid = {to_date(d) for d in cal["special_days"].get("eid", [])}
    special = np.array([2 if d in eid else 1 if d in holiday else 0 for d in days], np.int8)
    period = np.zeros(len(days), np.int8)
    for name in ["school_break", "summer", "ramadan"]:          # later wins = priority
        for a, b in cal["periods"].get(name, []):
            a, b = to_date(a), to_date(b)
            period[[a <= d <= b for d in days]] = PERIODS.index(name)
    weekend_names = set(cal.get("weekend", ["Saturday", "Sunday"]))
    weekend = np.array([d.strftime("%A") in weekend_names for d in days])
    return special, period, weekend


DEFAULT_CALENDAR = """weekend: [Saturday, Sunday]
special_days:
  holiday: [2025-12-17, 2026-01-01, 2026-03-20, 2026-04-09, 2026-05-01, 2026-06-16, 2026-07-25, 2026-08-13, 2026-08-25, 2026-10-15]  # verify religious dates
  eid: [2026-03-20, 2026-03-21, 2026-05-27, 2026-05-28]  # verify
periods:
  ramadan: [[2026-02-18, 2026-03-19]]  # verify
  summer: [[2026-07-01, 2026-08-31]]
  school_break: [[2025-12-21, 2026-01-04], [2026-03-22, 2026-03-29]]  # verify
"""


# --------------------------------------------------------------------------- cells
def haversine_km(lat1, lon1, lat2, lon2):
    p1, p2 = np.radians(lat1), np.radians(lat2)
    a = np.sin((p2 - p1) / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(np.radians(lon2 - lon1) / 2) ** 2
    return 12742 * np.arcsin(np.sqrt(a))


def area_from_distance(lat, lon):
    d = haversine_km(lat, lon, 36.8065, 10.1815)
    return np.where(d < 4, "urban", np.where(d <= 10, "suburban", "rural"))


def in_water(lat, lon):
    gulf = lon > 10.31 and 36.74 < lat < 36.85
    lake = ((lat - 36.812) / 0.020) ** 2 + ((lon - 10.235) / 0.040) ** 2 < 1
    return gulf or lake


def synth_cells(n, rng, first_site=200001):
    """Synthetic sites of 1-3 co-located cells in Greater Tunis."""
    sizes = []
    while sum(sizes) < n:
        sizes.append(min(int(rng.choice([1, 2, 3], p=[0.2, 0.45, 0.35])), n - sum(sizes)))
    n_sites = len(sizes)
    # stratified area targets so that small runs still contain every area type
    n_urban = max(1, round(0.45 * n_sites))
    n_rural = max(1, round(0.15 * n_sites)) if n_sites > 3 else 0
    targets = ["urban"] * n_urban + ["rural"] * n_rural
    targets += ["suburban"] * max(0, n_sites - len(targets))
    targets = list(rng.permutation(targets[:n_sites]))
    rows = []
    for s, (size, target) in enumerate(zip(sizes, targets)):
        while True:
            if target == "urban":
                r, th = 4 * np.sqrt(rng.random()), rng.uniform(0, 2 * np.pi)
                lat = 36.8065 + r * np.sin(th) / 111.0
                lon = 10.1815 + r * np.cos(th) / 89.0
            else:
                lat, lon = rng.uniform(36.70, 36.95), rng.uniform(10.00, 10.35)
            if (36.70 <= lat <= 36.95 and 10.00 <= lon <= 10.35 and not in_water(lat, lon)
                    and area_from_distance(lat, lon) == target):
                break
        if size == 1:
            bands = [str(rng.choice(["3", "20", "42"], p=[0.6, 0.25, 0.15]))]
        elif size == 2:
            bands = ["3", str(rng.choice(["20", "42", "1"], p=[0.6, 0.3, 0.1]))]
        else:
            bands = ["3", "20", str(rng.choice(["42", "1"], p=[0.65, 0.35]))]
        for k, band in enumerate(bands):
            bw = {"1": int(rng.choice([15, 20])), "3": int(rng.choice([15, 20], p=[0.3, 0.7])),
                  "20": 10, "42": 20}[band]
            rows.append(dict(site_id=first_site + s, cell_id=f"{first_site + s}_{k + 1}", band=band,
                             bandwidth_mhz=bw, lat=round(float(lat), 5), lon=round(float(lon), 5),
                             area_type=target, is_synthetic=True))
    df = pd.DataFrame(rows)
    # about 5 % of cells become campus (whole sites, never the only site of an area type)
    want = max(1, round(0.05 * n))
    site_info = df.groupby("site_id").agg(size=("cell_id", "size"), area=("area_type", "first"),
                                          has42=("band", lambda b: "42" in set(b)))
    got = 0
    for sid in rng.permutation(site_info.index.values):
        info = site_info.loc[sid]
        area_sites = (site_info.area == info.area).sum()
        if got + info["size"] <= want and not info.has42 and info.area != "rural" and area_sites > 1:
            df.loc[df.site_id == sid, "area_type"] = "campus"
            site_info.loc[sid, "area"] = "campus"
            got += info["size"]
        if got >= want:
            break
    if got == 0 and n_sites > 1:
        sid = site_info[site_info.area == "suburban"]["size"].idxmin()
        df.loc[df.site_id == sid, "area_type"] = "campus"
    return df


def load_cells(n, rng, fallbacks):
    path = ROOT / "data" / "input" / "cells.csv"
    if path.exists():
        df = pd.read_csv(path, dtype={"cell_id": str, "band": str})
        need = ["site_id", "cell_id", "band", "bandwidth_mhz", "lat", "lon"]
        missing = [c for c in need if c not in df.columns]
        if missing:
            sys.exit(f"cells.csv is missing columns: {missing}")
        if df[need].isna().any().any() or df.cell_id.duplicated().any() or not df.band.isin(BANDS).all():
            sys.exit("cells.csv has empty values, duplicate cell_id or a band outside 1/3/20/42")
        if "is_synthetic" not in df.columns:
            df["is_synthetic"] = False
        derived = area_from_distance(df.lat.values, df.lon.values)
        if "area_type" not in df.columns:
            df["area_type"] = derived
            idx = rng.choice(len(df), size=max(1, round(0.05 * len(df))), replace=False)
            df.loc[df.index[idx], "area_type"] = "campus"
            fallbacks.append("area_type derived from distance to Tunis centre (about 5% labelled campus).")
        else:
            df["area_type"] = df.area_type.fillna(pd.Series(derived, index=df.index))
        if len(df) > n:
            df = df.iloc[:n]
        elif len(df) < n:
            extra = synth_cells(n - len(df), rng, first_site=int(df.site_id.max()) + 100000)
            fallbacks.append(f"Cells: {len(df)} from cells.csv, topped up with {len(extra)} synthetic cells.")
            df = pd.concat([df, extra], ignore_index=True)
    else:
        df = synth_cells(n, rng)
        fallbacks.append(f"Cells: data/input/cells.csv missing - {n} SYNTHETIC cells in Greater Tunis.")
    df = df.reset_index(drop=True)
    per_mhz = np.where(df.band == "42", PARAMS["capacity_per_mhz_tdd42"], PARAMS["capacity_per_mhz_fdd"])
    df["capacity_mbps"] = np.floor(df.bandwidth_mhz.values * per_mhz).astype(np.int16)

    npath = ROOT / "data" / "input" / "nperf_zones.csv"
    cov = np.array([PARAMS["nperf_fallback"][a][0] for a in df.area_type], dtype=object)
    sites = df.site_id.unique()
    noise = pd.Series(rng.uniform(1 - PARAMS["nperf_noise"], 1 + PARAMS["nperf_noise"], len(sites)), index=sites)
    dl = np.array([PARAMS["nperf_fallback"][a][1] for a in df.area_type]) * noise.loc[df.site_id].values
    df["zone_coverage"] = cov
    df["zone_dl_mbps"] = np.round(dl, 1)
    if npath.exists():
        z = pd.read_csv(npath, dtype={"cell_id": str}).dropna().drop_duplicates("cell_id").set_index("cell_id")
        hit = df.cell_id.isin(z.index)
        df.loc[hit, "zone_coverage"] = z.loc[df.cell_id[hit], "zone_coverage"].values
        df.loc[hit, "zone_dl_mbps"] = z.loc[df.cell_id[hit], "zone_dl_mbps"].values
        if (~hit).any():
            fallbacks.append(f"nPerf: {int((~hit).sum())} cells not in nperf_zones.csv use PLACEHOLDER values.")
        if not df.zone_coverage.isin(COVERAGE).all():
            sys.exit(f"zone_coverage must be one of {COVERAGE}")
    else:
        fallbacks.append("nPerf: data/input/nperf_zones.csv missing - zone_coverage and zone_dl_mbps are "
                         "PLACEHOLDERS (area default, +/-20% noise per site).")
    base = np.array([PARAMS["rsrp_base"][a] for a in df.area_type], float)
    base += rng.normal(0, PARAMS["rsrp_cell_sigma"], len(df))
    base += np.where(df.band == "20", PARAMS["rsrp_band20_gain"], 0)
    df["rsrp_base_dbm"] = np.round(base, 1)
    df["is_coastal"] = df.lon >= PARAMS["coastal_lon_min"]
    return df


# --------------------------------------------------------------------------- weather
def synth_weather(days, rng):
    hours = len(days) * 24
    doy = np.repeat([d.timetuple().tm_yday for d in days], 24)
    h = np.tile(np.arange(24), len(days))
    daily = np.repeat(rng.normal(0, 1.8, len(days)), 24)
    temp = 19.5 - 8 * np.cos(2 * np.pi * (doy - 25) / 365) + 4 * np.sin(2 * np.pi * (h - 9) / 24) + daily
    wet_day = np.repeat(rng.random(len(days)) < 0.18 * (1 + np.cos(2 * np.pi * (doy[::24] - 15) / 365)), 24)
    rain = np.where(wet_day & (rng.random(hours) < 0.3), rng.exponential(1.0, hours), 0.0)
    return np.round(temp, 1), np.round(rain, 1)


def load_weather(cells, days, rng, fallbacks, t0):
    """Return temp, precip arrays [n_cells, n_hours] from Open-Meteo (cached) or synthetic fallback."""
    cache = ROOT / "data" / "weather"
    cache.mkdir(parents=True, exist_ok=True)
    glat = np.round(np.round(cells.lat / 0.045) * 0.045, 3)
    glon = np.round(np.round(cells.lon / 0.056) * 0.056, 3)
    points = sorted(set(zip(glat, glon)))
    start, end = days[0].isoformat(), days[-1].isoformat()
    n_hours = len(days) * 24
    temp = np.empty((len(points), n_hours), np.float32)
    rain = np.empty_like(temp)
    synth, n_cached, n_fetched, n_filled, consecutive_fail = [], 0, 0, 0, 0
    for i, (lat, lon) in enumerate(points):
        f = cache / f"openmeteo_{lat:.3f}_{lon:.3f}_{start}_{end}.json"
        data = None
        if f.exists():
            data = json.loads(f.read_text(encoding="utf-8"))["response"]
            n_cached += 1
        elif consecutive_fail < 3:
            params = dict(latitude=f"{lat:.3f}", longitude=f"{lon:.3f}", start_date=start, end_date=end,
                          hourly="temperature_2m,precipitation", timezone="Africa/Tunis")
            for attempt in range(5):
                try:
                    r = requests.get("https://archive-api.open-meteo.com/v1/archive", params=params, timeout=60)
                    if r.status_code == 429:
                        log("Open-Meteo rate limit, waiting 65 s", t0)
                        time.sleep(65)
                        continue
                    r.raise_for_status()
                    data = r.json()
                    if len(data["hourly"]["time"]) != n_hours:
                        raise ValueError("unexpected number of hours")
                    f.write_text(json.dumps({"fetched_on": dt.date.today().isoformat(), "url": r.url,
                                             "response": data}), encoding="utf-8")
                    n_fetched += 1
                    time.sleep(0.5)
                    break
                except Exception as exc:  # network or format problem
                    log(f"Open-Meteo attempt {attempt + 1} failed: {exc}", t0)
                    data = None
                    time.sleep(2 * (attempt + 1))
            consecutive_fail = 0 if data is not None else consecutive_fail + 1
        ok = data is not None
        if ok:
            t = pd.Series(data["hourly"]["temperature_2m"], dtype=float)
            p = pd.Series(data["hourly"]["precipitation"], dtype=float)
            missing = int(t.isna().sum() + p.isna().sum())
            ok = missing <= 0.02 * n_hours
            if ok:
                n_filled += missing
                temp[i] = t.interpolate(limit_direction="both").values
                rain[i] = p.fillna(0).values
        if not ok:
            synth.append(i)
    if synth:
        st, sr = synth_weather(days, rng)
        temp[synth], rain[synth] = st, sr
        fallbacks.append(f"Weather: SYNTHETIC model used for {len(synth)} of {len(points)} grid points "
                         "(Open-Meteo unreachable or incomplete).")
    note = (f"Open-Meteo archive: {len(points) - len(synth)} of {len(points)} grid points "
            f"({n_fetched} downloaded in this run, {n_cached} read from cache, {n_filled} missing hourly values filled).")
    point_of = {p: i for i, p in enumerate(points)}
    idx = np.array([point_of[(a, b)] for a, b in zip(glat, glon)])
    return temp[idx], rain[idx], note


# --------------------------------------------------------------------------- devices, events
def make_devices(n, cells, rng):
    mix = PARAMS["device_mix"]
    counts = [int(round(mix[t] * n)) for t in DEVICE_TYPES]
    counts[0] += n - sum(counts)
    dtype = rng.permutation(np.repeat(np.arange(4), counts)).astype(np.int8)
    demand = cells.area_type.map(PARAMS["area_demand"]).values.astype(float)
    is42 = (cells.band == "42").values
    w = demand * np.where(is42, PARAMS["band42_weight_non_router"], 1.0)
    w /= w.sum()
    home = rng.choice(len(cells), n, p=w)
    work = rng.choice(len(cells), n, p=w)
    routers = np.flatnonzero(dtype == 2)
    rw = demand * (is42 if is42.any() else 1)
    home[routers] = rng.choice(len(cells), len(routers), p=rw / rw.sum())
    campus_home = (cells.area_type == "campus").values[home]      # campus residents study where they live
    work = np.where((dtype == 0) & ~campus_home, work, home)
    return dtype, home.astype(np.int16), work.astype(np.int16)


def make_events(cells, days, period, weekend, rng):
    n_cells = len(cells)
    cand = np.flatnonzero(cells.area_type.isin(["urban", "suburban"]).values & (cells.band != "42").values)
    if len(cand) == 0:
        cand = np.arange(n_cells)
    lo, hi = PARAMS["venue_cells"]
    venues = rng.choice(cand, size=min(int(rng.integers(lo, hi + 1)), len(cand)), replace=False)
    months = sorted({(d.year, d.month) for d in days})
    events, used = [], set()

    def add(cell, day, kind, start_hour):
        if (cell, day) in used:
            return
        used.add((cell, day))
        hours = int(rng.integers(PARAMS["event_hours"][0], PARAMS["event_hours"][1] + 1))
        start = day * 96 + start_hour * 4
        events.append(dict(cell=int(cell), day=day, start_slot=start,
                           end_slot=min(start + hours * 4, len(days) * 96), kind=kind,
                           uplift=float(rng.uniform(*PARAMS["event_total_uplift"])),
                           venue=bool(cell in venues)))

    for y, m in months:
        mdays = [i for i, d in enumerate(days) if (d.year, d.month) == (y, m)]
        sdays = [i for i in mdays if period[i] == PERIODS.index("summer")]
        for v in venues:
            k = int(rng.integers(PARAMS["events_per_venue_month"][0], PARAMS["events_per_venue_month"][1] + 1))
            if sdays:
                k = max(k, 2)
                for d in rng.choice(sdays, size=min(k, len(sdays)), replace=False):
                    add(v, int(d), str(rng.choice(["concert", "festival"])), int(rng.integers(19, 21)))
            else:
                we = [i for i in mdays if weekend[i]]
                for d in rng.choice(we, size=min(k, len(we)), replace=False) if we else []:
                    if rng.random() < PARAMS["offseason_concert_prob"]:
                        kind = str(rng.choice(["concert", "festival"]))
                    else:
                        kind = "match"
                    add(v, int(d), kind, int(rng.integers(18, 21)))
        others = np.setdiff1d(np.arange(n_cells), venues)
        if len(others):
            for _ in range(max(1, rng.poisson(PARAMS["other_events_per_cell_month"] * len(others)))):
                add(int(rng.choice(others)), int(rng.choice(mdays)), "other", int(rng.integers(10, 21)))
    return events, venues


def make_imperfections(n_cells, n_days, rng):
    """Outages and anomalies as (cell, start_slot, end_slot) on non-overlapping cell-days."""
    total = n_cells * n_days
    n_out = max(1, round(total * PARAMS["outage_cell_day_rate"]))
    n_an = max(1, round(total * PARAMS["anomaly_cell_day_rate"]))
    pick = rng.choice(total, size=n_out + n_an, replace=False)

    def window(code, hours_range):
        cell, day = divmod(int(code), n_days)
        length = int(rng.integers(hours_range[0] * 4, hours_range[1] * 4 + 1))
        start = day * 96 + int(rng.integers(0, 96 - length + 1))   # stays inside the cell-day
        return dict(cell=cell, start_slot=start, end_slot=start + length)

    outages = [window(c, PARAMS["outage_hours"]) for c in pick[:n_out]]
    anomalies = [dict(window(c, PARAMS["anomaly_hours"]), factor=float(rng.uniform(*PARAMS["anomaly_factor"])))
                 for c in pick[n_out:]]
    return outages, anomalies


def build_effects(cells, special, period, temp, rain, events, outages, anomalies, rng):
    """Matrices [n_cells, n_slots]: traffic multiplier, event code, outage mask."""
    n_cells, n_days = len(cells), len(special)
    n_slots = n_days * 96
    day = np.arange(n_slots) // 96
    hour = (np.arange(n_slots) % 96) // 4
    growth = (1 + PARAMS["growth_per_month"]) ** (day / 30.4375)
    day_boost = np.where(special > 0, rng.uniform(*PARAMS["special_day_boost"], n_days), 1.0)
    eff = np.tile((growth * day_boost[day]).astype(np.float32), (n_cells, 1))
    summer = period[day] == PERIODS.index("summer")
    brk = period[day] == PERIODS.index("school_break")
    hot_h = (hour >= PARAMS["hot_hours"][0]) & (hour < PARAMS["hot_hours"][1])
    for c in range(n_cells):
        area = cells.area_type.iat[c]
        if area == "campus":
            eff[c, summer] *= PARAMS["summer_campus"]
            eff[c, brk] *= PARAMS["school_break_campus"]
        elif area == "urban" or cells.is_coastal.iat[c]:
            eff[c, summer] *= PARAMS["summer_urban_coastal"]
        eff[c, np.repeat(rain[c] > PARAMS["rain_threshold_mm"], 4)] *= PARAMS["rain_boost"]
        eff[c, (np.repeat(temp[c], 4) > PARAMS["hot_threshold_c"]) & hot_h] *= PARAMS["hot_boost"]
    event_code = np.zeros((n_cells, n_slots), np.int8)
    for e in events:
        s = slice(e["start_slot"], e["end_slot"])
        event_code[e["cell"], s] = EVENTS.index(e["kind"])
        eff[e["cell"], s] *= np.float32(np.sqrt(1 + e["uplift"]))      # rate half of the uplift
    for a in anomalies:
        eff[a["cell"], a["start_slot"]:a["end_slot"]] *= np.float32(a["factor"])
    outage = np.zeros((n_cells, n_slots), bool)
    for o in outages:
        outage[o["cell"], o["start_slot"]:o["end_slot"]] = True
    return eff, event_code, outage


# --------------------------------------------------------------------------- sessions
def hour_cdfs(special_d, period_d, weekend_d, friday):
    """Cumulative start-hour distribution per home area type for one day."""
    P = {k: np.array(v, float) for k, v in PARAMS["profiles"].items()}
    ram = period_d == PERIODS.index("ramadan")
    free = weekend_d or special_d > 0
    out = []
    for area in AREAS:
        if ram:
            p = P["ramadan"].copy()
        elif free:
            p = P["weekend"].copy()
        else:
            p = P["campus_weekday" if area == "campus" else "weekday"].copy()
            if period_d != PERIODS.index("normal") and area != "campus":
                w = PARAMS["summer_break_weekday_blend_weekend"]
                p = (1 - w) * p / p.sum() + w * P["weekend"] / P["weekend"].sum()
        if period_d == PERIODS.index("summer"):
            p[[22, 23, 0]] *= PARAMS["summer_late_evening_factor"]
        if friday and not free and not ram:
            for h, f in PARAMS["friday_dip"].items():
                p[int(h)] *= f
        if area == "rural":
            p = p ** PARAMS["rural_flatten"]
        out.append(np.cumsum(p / p.sum()))
    return np.array(out)


def service_cdfs(period_d):
    """Cumulative service distribution [device_type, hour, service] for one day."""
    mix = np.zeros((4, 24, len(SERVICES)))
    for i, t in enumerate(DEVICE_TYPES):
        for s, v in PARAMS["service_mix"][t].items():
            mix[i, :, SERVICES.index(s)] = v
    key = "video_boost_ramadan_night" if period_d == PERIODS.index("ramadan") else "video_boost_evening"
    boost = PARAMS[key]
    mix[:, boost["hours"], SERVICES.index("video")] *= boost["factor"]
    cdf = np.cumsum(mix / mix.sum(axis=2, keepdims=True), axis=2)
    cdf[:, :, -1] = 1.0
    return cdf


class Simulator:
    def __init__(self, cells, dev_type, home, work, special, period, weekend, days, events,
                 eff, outage, seed):
        self.cells, self.dev_type, self.home, self.work = cells, dev_type, home, work
        self.special, self.period, self.weekend, self.days = special, period, weekend, days
        self.eff, self.outage = eff, outage
        self.n_slots = len(days) * 96
        self.rng = np.random.default_rng([seed, 100])
        self.area = np.array([AREAS.index(a) for a in cells.area_type], np.int8)
        self.rsrp_base = cells.rsrp_base_dbm.values.astype(np.float32)
        self.busy_until = np.zeros(len(dev_type), np.int64)       # no two sessions share a bucket
        self.next_sid = 1
        self.n_sessions = 0
        self.n_handover = 0
        self.events_by_day = {}
        for e in events:
            self.events_by_day.setdefault(e["day"], []).append(e)
        self.sessions_per_day = np.array([PARAMS["sessions_per_day"][t] for t in DEVICE_TYPES], float)
        svc = np.array([PARAMS["services"][s] for s in SERVICES], float)
        self.rate, self.act_share, self.ul_share, self.median_min = svc.T
        self.neighbour = self._neighbours()

    def _neighbours(self):
        """For each cell: a cell on the nearest other site (same band preferred)."""
        c = self.cells
        out = np.full(len(c), -1, np.int16)
        for i in range(len(c)):
            other = np.flatnonzero((c.site_id != c.site_id.iat[i]).values)
            if not len(other):
                continue
            d = haversine_km(c.lat.iat[i], c.lon.iat[i], c.lat.values[other], c.lon.values[other])
            near = other[c.site_id.values[other] == c.site_id.values[other[np.argmin(d)]]]
            same = near[c.band.values[near] == c.band.iat[i]]
            non42 = near[c.band.values[near] != "42"]
            out[i] = same[0] if len(same) else non42[0] if len(non42) else near[0]
        return out

    def _draw_service(self, scdf, dtype, hour):
        u = self.rng.random(len(dtype))
        return (u[:, None] > scdf[dtype, hour]).sum(axis=1).astype(np.int8)

    def day(self, d):
        """Generate all sessions that are drawn for day d and return their bucket rows."""
        rng, P = self.rng, PARAMS
        n_dev = len(self.dev_type)
        free = bool(self.weekend[d] or self.special[d] > 0)
        hcdf = hour_cdfs(self.special[d], self.period[d], self.weekend[d], self.days[d].weekday() == 4)
        scdf = service_cdfs(self.period[d])

        n = rng.poisson(self.sessions_per_day[self.dev_type])
        dev = np.repeat(np.arange(n_dev, dtype=np.int32), n)
        dtype = self.dev_type[dev]
        u = rng.random(len(dev))
        hour = np.minimum((u[:, None] > hcdf[self.area[self.home[dev]]]).sum(axis=1), 23)
        start = d * 86400 + hour * 3600 + rng.integers(0, 3600, len(dev))
        cell = self.home[dev].copy()
        phone = dtype == 0
        if not free:
            at_work = (phone & (hour >= P["work_hours"][0]) & (hour < P["work_hours"][1])
                       & (rng.random(len(dev)) < P["work_cell_prob"]))
            cell[at_work] = self.work[dev[at_work]]
        n_cells = len(self.cells)
        if n_cells > 1:
            travel = np.flatnonzero(phone & (rng.random(len(dev)) < P["travel_prob"]))
            cell[travel] = (cell[travel] + rng.integers(1, n_cells, len(travel))) % n_cells
        if free:      # campus cells are much quieter on weekends and holidays
            drop = ((self.area[cell] == AREAS.index("campus")) & (dtype <= 1)
                    & (rng.random(len(dev)) < P["campus_nonworkday_session_drop"]))
            keep = ~drop
            dev, start, cell, hour = dev[keep], start[keep], cell[keep], hour[keep]
        svc = self._draw_service(scdf, self.dev_type[dev], hour)

        # event visitors: extra smartphone sessions at the venue (the other half of the uplift)
        phones = np.flatnonzero(self.dev_type == 0)
        for e in self.events_by_day.get(d, []):
            s0, s1 = e["start_slot"] * BUCKET - BUCKET, e["end_slot"] * BUCKET - BUCKET
            base = int(((cell == e["cell"]) & (start >= s0) & (start < s1)).sum())
            extra = rng.poisson(base * (np.sqrt(1 + e["uplift"]) - 1))
            if not extra or not len(phones):
                continue
            vdev = rng.choice(phones, size=extra).astype(np.int32)
            vstart = rng.integers(s0, s1, extra)
            vhour = np.minimum((vstart - d * 86400) // 3600, 23)
            dev = np.concatenate([dev, vdev])
            start = np.concatenate([start, vstart])
            cell = np.concatenate([cell, np.full(extra, e["cell"], cell.dtype)])
            svc = np.concatenate([svc, self._draw_service(scdf, self.dev_type[vdev], vhour)])

        dur = rng.lognormal(np.log(self.median_min[svc] * 60), P["duration_sigma"])
        dur = np.clip(np.round(dur), 10, P["duration_cap_min"] * 60).astype(np.int64)

        # keep each device's sessions in separate 15-min buckets (process k-th session of all devices)
        order = np.lexsort((start, dev))
        dev, start, cell, svc, dur = dev[order], start[order], cell[order], svc[order], dur[order]
        first = np.r_[True, dev[1:] != dev[:-1]]
        rank = np.arange(len(dev)) - np.maximum.accumulate(np.where(first, np.arange(len(dev)), 0))
        by_rank = np.argsort(rank, kind="stable")
        bounds = np.r_[0, np.cumsum(np.bincount(rank))]
        jitter = rng.integers(0, 300, len(dev))
        for k in range(len(bounds) - 1):
            i = by_rank[bounds[k]:bounds[k + 1]]
            busy = self.busy_until[dev[i]]
            late = start[i] < busy
            start[i[late]] = busy[late] + jitter[i[late]]
            self.busy_until[dev[i]] = -(-(start[i] + dur[i]) // BUCKET) * BUCKET
        period_end = self.n_slots * BUCKET
        end = np.minimum(start + dur, period_end)
        keep = (end - start) >= 2
        dev, start, end, cell, svc = dev[keep], start[keep], end[keep], cell[keep], svc[keep]
        order = np.argsort(start, kind="stable")
        dev, start, end, cell, svc = dev[order], start[order], end[order], cell[order], svc[order]
        ns = len(dev)
        sid = np.arange(self.next_sid, self.next_sid + ns, dtype=np.int64)
        self.next_sid += ns
        self.n_sessions += ns

        # handover: split the session into two segments on two sites
        hod = (start % 86400) // 3600
        prob = np.where(np.isin(hod, P["commute_hours"]), P["handover_prob_commute"], P["handover_prob_other"])
        ho = np.flatnonzero((self.dev_type[dev] == 0) & (rng.random(ns) < prob) & (self.neighbour[cell] >= 0))
        self.n_handover += len(ho)
        moment = start[ho] + 1 + np.floor(rng.random(len(ho)) * (end[ho] - start[ho] - 1)).astype(np.int64)
        seg_start = start.copy()
        seg_end = end.copy()
        seg_end[ho] = moment
        owner = np.concatenate([np.arange(ns), ho])
        a = np.concatenate([seg_start, moment])
        b = np.concatenate([seg_end, end[ho]])
        seg_cell = np.concatenate([cell, self.neighbour[cell[ho]]])

        # vectorised split of segments into 15-min buckets
        first_bucket = a // BUCKET
        nb = (b - 1) // BUCKET - first_bucket + 1
        rep = np.repeat(np.arange(len(a)), nb)
        k = np.arange(nb.sum()) - np.repeat(np.cumsum(nb) - nb, nb)
        slot = first_bucket[rep] + k
        ov = np.minimum(b[rep], (slot + 1) * BUCKET) - np.maximum(a[rep], slot * BUCKET)
        s = owner[rep]
        c = seg_cell[rep]
        inside = slot < self.n_slots
        slot, ov, s, c = slot[inside], ov[inside], s[inside], c[inside]
        alive = ~self.outage[c, slot]
        slot, ov, s, c = slot[alive], ov[alive], s[alive], c[alive]

        m = len(slot)
        v = svc[s]
        act = np.round(ov * self.act_share[v] * rng.uniform(*P["active_uniform"], m))
        act = np.clip(act, 1, ov)
        total = (act * self.rate[v] / 8 * rng.lognormal(0, P["rate_noise_sigma"], m) * self.eff[c, slot])
        ul = total * self.ul_share[v]
        rsrp = np.round(self.rsrp_base[c] + rng.normal(0, P["rsrp_noise_sigma"], m))
        return dict(slot=slot.astype(np.int32), sid=sid[s], dev=dev[s].astype(np.int32),
                    start=start[s].astype(np.int32), end=end[s].astype(np.int32), svc=v.astype(np.int8),
                    cell=c.astype(np.int16), act=act.astype(np.int16), dl=(total - ul).astype(np.float32),
                    ul=ul.astype(np.float32), rsrp=np.clip(rsrp, -140, -44).astype(np.int16))


# --------------------------------------------------------------------------- output
def cat(codes, categories):
    return pd.Categorical.from_codes(codes, categories=categories)


def prefixed_ids(prefix, numbers, width):
    digits = pc.utf8_lpad(pa.array(numbers).cast(pa.string()), width=width, padding="0")
    return pc.binary_join_element_wise(pa.scalar(prefix), digits, "")


class Writer:
    def __init__(self, out, cells, days, t0_date, special, period, temp, rain, event_code, outage, dev_type):
        self.out, self.cells, self.days = out, cells, days
        self.origin = np.datetime64(t0_date.isoformat(), "ms")
        self.special, self.period, self.temp, self.rain = special, period, temp, rain
        self.event_code, self.outage, self.dev_type = event_code, outage, dev_type
        self.device_ids = prefixed_ids("D", np.arange(1, len(dev_type) + 1), 6)
        self.cell_ids = list(cells.cell_id)
        c = cells
        self.attr = dict(
            site_id=c.site_id.values.astype(np.int32),
            band=np.array([BANDS.index(b) for b in c.band], np.int8),
            bandwidth_mhz=c.bandwidth_mhz.values.astype(np.int8),
            capacity_mbps=c.capacity_mbps.values.astype(np.int16),
            lat=c.lat.values.astype(np.float64), lon=c.lon.values.astype(np.float64),
            area_type=np.array([AREAS.index(a) for a in c.area_type], np.int8),
            zone_coverage=np.array([COVERAGE.index(z) for z in c.zone_coverage], np.int8),
            zone_dl_mbps=c.zone_dl_mbps.values.astype(np.float32))

    def times(self, seconds):
        return self.origin + (seconds.astype(np.int64) * 1000).astype("timedelta64[ms]")

    def month(self, tag, r, slot0, slot1):
        """Write the dataset and cell_view files of one month (rows r have slot0 <= slot < slot1)."""
        order = np.lexsort((r["sid"], r["cell"], r["slot"]))
        r = {k: v[order] for k, v in r.items()}
        slot, cell, A = r["slot"], r["cell"], self.attr
        day, hr = slot // 96, slot // 4
        dl, ul, act = r["dl"], r["ul"], r["act"]
        df = pd.DataFrame({
            "timestamp": self.times(slot.astype(np.int64) * BUCKET),
            "session_id": pd.arrays.ArrowStringArray(prefixed_ids("S", r["sid"], 9)),
            "device_id": pd.arrays.ArrowStringArray(self.device_ids.take(pa.array(r["dev"]))),
            "device_type": cat(self.dev_type[r["dev"]], DEVICE_TYPES),
            "session_start": self.times(r["start"]),
            "session_end": self.times(r["end"]),
            "service_type": cat(r["svc"], SERVICES),
            "dl_mb": dl, "ul_mb": ul, "active_sec": act,
            "avg_rate_mbps": ((dl.astype(np.float64) + ul) * 8 / act).astype(np.float32),
            "rsrp_dbm": r["rsrp"],
            "site_id": A["site_id"][cell],
            "cell_id": cat(cell, self.cell_ids),
            "band": cat(A["band"][cell], BANDS),
            "bandwidth_mhz": A["bandwidth_mhz"][cell],
            "capacity_mbps": A["capacity_mbps"][cell],
            "lat": A["lat"][cell], "lon": A["lon"][cell],
            "area_type": cat(A["area_type"][cell], AREAS),
            "zone_coverage": cat(A["zone_coverage"][cell], COVERAGE),
            "zone_dl_mbps": A["zone_dl_mbps"][cell],
            "special_day": cat(self.special[day], SPECIAL_DAYS),
            "period": cat(self.period[day], PERIODS),
            "local_event": cat(self.event_code[cell, slot], EVENTS),
            "temperature_c": self.temp[cell, hr].astype(np.float32),
            "precip_mm": self.rain[cell, hr].astype(np.float32),
        }, copy=False)
        assert list(df.columns) == DATASET_COLUMNS
        df.to_parquet(self.out / "raw" / f"dataset_{tag}.parquet", index=False, compression="zstd")
        n_rows = len(df)
        del df

        # cell_view: full grid for the month
        n_cells, n_slots = len(self.cells), slot1 - slot0
        key = (slot - slot0).astype(np.int64) * n_cells + cell
        size = n_slots * n_cells
        count = np.bincount(key, minlength=size)     # rows are unique per (device, cell, slot)
        sdl = np.bincount(key, weights=dl.astype(np.float64), minlength=size)
        sul = np.bincount(key, weights=ul.astype(np.float64), minlength=size)
        srs = np.bincount(key, weights=r["rsrp"].astype(np.float64), minlength=size)
        gslot = np.repeat(np.arange(slot0, slot1), n_cells)
        gcell = np.tile(np.arange(n_cells), n_slots)
        base = self.cells.rsrp_base_dbm.values[gcell]
        rsrp = np.where(count > 0, srs / np.maximum(count, 1), base)
        traffic = sdl + sul
        load = traffic * 8 / (A["capacity_mbps"][gcell].astype(np.float64) * BUCKET)
        active = count.astype(np.float32)
        off = self.outage[gcell, gslot]
        for arr in (traffic, sdl, sul, load, rsrp, active):
            arr[off] = np.nan
        gday, ghr = gslot // 96, gslot // 4
        cv = pd.DataFrame({
            "timestamp": self.times(gslot.astype(np.int64) * BUCKET),
            "cell_id": cat(gcell, self.cell_ids),
            "traffic_mb": traffic, "dl_mb": sdl, "ul_mb": sul, "active_devices": active,
            "avg_rsrp_dbm": rsrp.astype(np.float32), "load_pct": load.astype(np.float32),
            "special_day": cat(self.special[gday], SPECIAL_DAYS),
            "period": cat(self.period[gday], PERIODS),
            "local_event": cat(self.event_code[gcell, gslot], EVENTS),
            "temperature_c": self.temp[gcell, ghr].astype(np.float32),
            "precip_mm": self.rain[gcell, ghr].astype(np.float32),
        })
        assert list(cv.columns) == CELL_VIEW_COLUMNS
        cv.to_parquet(self.out / "cell_view" / f"cell_view_{tag}.parquet", index=False, compression="zstd")
        return n_rows, len(cv)


# --------------------------------------------------------------------------- main
def month_ranges(start, months):
    """List of (tag, first_day_index, end_day_index) and the list of days."""
    end = (pd.Timestamp(start) + pd.DateOffset(months=months)).date()
    days = [start + dt.timedelta(i) for i in range((end - start).days)]
    ranges = []
    for i, d in enumerate(days):
        tag = f"{d.year}-{d.month:02d}"
        if not ranges or ranges[-1][0] != tag:
            ranges.append([tag, i, i + 1])
        else:
            ranges[-1][2] = i + 1
    return ranges, days


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--preset", choices=list(PRESETS))
    ap.add_argument("--cells", type=int)
    ap.add_argument("--devices", type=int)
    ap.add_argument("--start")
    ap.add_argument("--months", type=int)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out")
    args = ap.parse_args()
    overrides = [k for k in ("cells", "devices", "start", "months", "out") if getattr(args, k) is not None]
    name = args.preset if args.preset and not set(overrides) - {"out"} else "custom"
    cfg = dict(PRESETS.get(args.preset or "pilot"))
    if name == "custom":
        cfg["out"] = "data/custom"
    cfg.update({k: getattr(args, k) for k in overrides})
    if cfg["cells"] < 1 or cfg["devices"] < 1 or cfg["months"] < 1:
        ap.error("cells, devices and months must be positive")

    t0 = time.time()
    seed = args.seed
    out = Path(cfg["out"])
    out = out if out.is_absolute() else ROOT / out
    for sub in ("raw", "cell_view", "ground_truth"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    for pattern in ("raw/dataset_*.parquet", "cell_view/cell_view_*.parquet", "cell_view_all.parquet"):
        for old in out.glob(pattern):      # remove stale output of an earlier run in this folder
            old.unlink()

    fallbacks = []
    start_date = dt.date.fromisoformat(cfg["start"])
    ranges, days = month_ranges(start_date, cfg["months"])
    special, period, weekend = load_calendar(days)
    rng = lambda k: np.random.default_rng([seed, k])
    cells = load_cells(cfg["cells"], rng(1), fallbacks)
    log(f"{len(cells)} cells, {cells.site_id.nunique()} sites", t0)
    temp, rain, weather_note = load_weather(cells, days, rng(2), fallbacks, t0)
    log(weather_note, t0)
    dev_type, home, work = make_devices(cfg["devices"], cells, rng(3))
    events, venues = make_events(cells, days, period, weekend, rng(4))
    outages, anomalies = make_imperfections(len(cells), len(days), rng(5))
    eff, event_code, outage = build_effects(cells, special, period, temp, rain, events, outages,
                                            anomalies, rng(6))

    cells_out = cells[["site_id", "cell_id", "band", "bandwidth_mhz", "capacity_mbps", "lat", "lon",
                       "area_type", "zone_coverage", "zone_dl_mbps", "rsrp_base_dbm", "is_coastal",
                       "is_synthetic"]].copy()
    cells_out["is_venue"] = np.isin(np.arange(len(cells)), venues)
    cells_out.to_csv(out / "cells.csv", index=False)
    ids = np.array(cells.cell_id)
    pd.DataFrame({
        "device_id": [f"D{i:06d}" for i in range(1, len(dev_type) + 1)],
        "device_type": np.array(DEVICE_TYPES)[dev_type],
        "home_cell_id": ids[home], "work_cell_id": ids[work]}).to_csv(out / "devices.csv", index=False)
    origin = pd.Timestamp(start_date)

    def truth(items, filename, extra):
        rows = [dict(cell_id=ids[i["cell"]], start=origin + pd.Timedelta(minutes=15 * i["start_slot"]),
                     end=origin + pd.Timedelta(minutes=15 * i["end_slot"]), **{k: i[k] for k in extra})
                for i in items]
        pd.DataFrame(rows, columns=["cell_id", "start", "end", *extra]).sort_values(["start", "cell_id"]) \
            .to_csv(out / "ground_truth" / filename, index=False)

    truth(outages, "outages.csv", [])
    truth(anomalies, "anomalies.csv", ["factor"])
    truth(events, "events.csv", ["kind", "uplift", "venue"])

    sim = Simulator(cells, dev_type, home, work, special, period, weekend, days, events, eff, outage, seed)
    writer = Writer(out, cells, days, start_date, special, period, temp, rain, event_code, outage, dev_type)
    carry, month_rows, cv_rows = None, {}, 0
    for tag, d0, d1 in ranges:
        chunks = [carry] if carry is not None else []
        chunks += [sim.day(d) for d in range(d0, d1)]
        rows = {k: np.concatenate([c[k] for c in chunks]) for k in chunks[0]}
        del chunks
        now = rows["slot"] < d1 * 96
        carry = {k: v[~now] for k, v in rows.items()}      # rows that belong to a later month
        rows = {k: v[now] for k, v in rows.items()}
        n, ncv = writer.month(tag, rows, d0 * 96, d1 * 96)
        month_rows[tag] = n
        cv_rows += ncv
        log(f"{tag}: {n:,} dataset rows, {ncv:,} cell_view rows, {len(carry['slot']):,} rows carried over", t0)
        del rows
    assert len(carry["slot"]) == 0, "rows left in the carry-over buffer"

    parts = sorted((out / "cell_view").glob("cell_view_*.parquet"))
    schema = pq.read_schema(parts[0])
    with pq.ParquetWriter(out / "cell_view_all.parquet", schema, compression="zstd") as w:
        for p in parts:
            w.write_table(pq.read_table(p).cast(schema))

    run = dict(
        name=name, seed=seed, cells=len(cells), devices=cfg["devices"], start=days[0].isoformat(),
        end=days[-1].isoformat(), months=cfg["months"],
        out=str(out.relative_to(ROOT).as_posix() if out.is_relative_to(ROOT) else out),
        generated_on=dt.datetime.now().isoformat(timespec="seconds"),
        run_seconds=round(time.time() - t0, 1), dataset_rows=sum(month_rows.values()),
        dataset_rows_by_month=month_rows, cell_view_rows=cv_rows, sessions_generated=sim.n_sessions,
        handover_sessions=sim.n_handover, n_outages=len(outages), n_anomalies=len(anomalies),
        n_events=len(events), venue_cells=[str(ids[v]) for v in venues], weather=weather_note,
        fallbacks=fallbacks, versions=dict(numpy=np.__version__, pandas=pd.__version__, pyarrow=pa.__version__),
        params=PARAMS)
    (ROOT / "config").mkdir(exist_ok=True)
    (ROOT / "config" / f"run_{name}.json").write_text(json.dumps(run, indent=2), encoding="utf-8")
    log(f"done: {run['dataset_rows']:,} dataset rows in {out}", t0)


if __name__ == "__main__":
    main()
