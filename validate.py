#!/usr/bin/env python
"""Re-run the dataset validation checks on existing output and write reports/report_<run>.md.

    python validate.py --run pilot|full|custom

Reads the data month by month. Exits with code 1 if any check fails.
The expected schema is declared here independently of generate.py.
"""
import argparse
import json
import sys
import time
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc

ROOT = Path(__file__).resolve().parent

SCHEMA = [  # column, kind (dataset schema)
    ("timestamp", "datetime"), ("session_id", "string"), ("device_id", "string"),
    ("device_type", "category"), ("session_start", "datetime"), ("session_end", "datetime"),
    ("service_type", "category"), ("dl_mb", "float32"), ("ul_mb", "float32"), ("active_sec", "int16"),
    ("avg_rate_mbps", "float32"), ("rsrp_dbm", "int16"), ("site_id", "int32"), ("cell_id", "category"),
    ("band", "category"), ("bandwidth_mhz", "int8"), ("capacity_mbps", "int16"), ("lat", "float64"),
    ("lon", "float64"), ("area_type", "category"), ("zone_coverage", "category"),
    ("zone_dl_mbps", "float32"), ("special_day", "category"), ("period", "category"),
    ("local_event", "category"), ("temperature_c", "float32"), ("precip_mm", "float32")]
ALLOWED = {
    "device_type": {"smartphone", "tablet", "router", "iot"},
    "service_type": {"video", "social", "web", "messaging", "gaming", "fwa_mixed", "telemetry"},
    "band": {"1", "3", "20", "42"}, "area_type": {"urban", "suburban", "rural", "campus"},
    "zone_coverage": {"none", "2G", "3G", "4G", "4G+", "5G"}, "special_day": {"none", "holiday", "eid"},
    "period": {"normal", "ramadan", "summer", "school_break"},
    "local_event": {"none", "match", "concert", "festival", "other"}}
CV_COLUMNS = ["timestamp", "cell_id", "traffic_mb", "dl_mb", "ul_mb", "active_devices", "avg_rsrp_dbm",
              "load_pct", "special_day", "period", "local_event", "temperature_c", "precip_mm"]
USAGE_TARGETS = {"smartphone": (250, 600), "tablet": (200, 500), "router": (4000, 12000), "iot": (0.1, 2)}
# categorical slots validated for colour-vision deficiency (dataviz reference palette)
COLORS = ["#2a78d6", "#1baf7a", "#eda100", "#4a3aa7"]


def dtype_ok(series, kind):
    d = series.dtype
    if kind == "datetime":
        return d.kind == "M" and getattr(d, "tz", None) is None
    if kind == "string":
        return pd.api.types.is_string_dtype(d) and not isinstance(d, pd.CategoricalDtype)
    if kind == "category":
        return isinstance(d, pd.CategoricalDtype)
    return str(d) == kind


class Checks:
    def __init__(self):
        self.items = {}

    def add(self, name, ok, detail=""):
        """Accumulate: a check fails if any of its calls fails."""
        item = self.items.setdefault(name, dict(ok=True, details=[]))
        item["ok"] &= bool(ok)
        if detail and (not ok or detail not in item["details"]):
            item["details"].append(detail)


def id_numbers(series, prefix, digits):
    arr = pa.array(series.array)
    good = pc.all(pc.match_substring_regex(arr, f"^{prefix}[0-9]{{{digits}}}$")).as_py()
    if not good:
        return None
    return pc.utf8_slice_codeunits(arr, 1).cast(pa.int64()).to_numpy(zero_copy_only=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", default="pilot")
    args = ap.parse_args()
    t0 = time.time()
    cfg_path = ROOT / "config" / f"run_{args.run}.json"
    if not cfg_path.exists():
        sys.exit(f"{cfg_path} not found: run generate.py first")
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    out = Path(cfg["out"])
    out = out if out.is_absolute() else ROOT / out
    cells = pd.read_csv(out / "cells.csv", dtype={"cell_id": str, "band": str})
    devices = pd.read_csv(out / "devices.csv")
    start, end = pd.Timestamp(cfg["start"]), pd.Timestamp(cfg["end"]) + pd.Timedelta(days=1)
    n_days = (end - start).days
    n_slots = n_days * 96

    ck = Checks()
    C_SCHEMA = "Columns exactly as section 3 (names, order, dtypes, allowed values); no nulls"
    C_SESSION = "session_id unique per session, one device each; times consistent; 1 <= active_sec <= 900"
    C_DUP = "No duplicate (device_id, cell_id, timestamp) rows"
    C_USAGE = "Average daily usage per device inside targets"
    C_TOTAL = "cell_view total = dataset total (0.01%) and cell_view grid complete"
    C_PEAK = "Peak hour: normal weekdays 20:00-22:00; Ramadan 22:00-23:00"
    C_ZERO = "Zero slots below 10% for every urban cell"
    C_LOAD = "load_pct maximum below 1.0"
    C_EXTRA = "Extra: derived columns, outage slots and ground truth consistent"

    files = sorted((out / "raw").glob("dataset_*.parquet"))
    expected_months = list(pd.period_range(start, end - pd.Timedelta(days=1), freq="M").astype(str))
    ck.add(C_SCHEMA, [f.stem.split("_")[1] for f in files] == expected_months,
           f"{len(files)} monthly files, expected {len(expected_months)}")

    seen = np.zeros(cfg["sessions_generated"] + 2, bool)
    carried = pd.DataFrame(columns=["sid", "dev", "start", "end", "svc"])
    usage = pd.Series(0.0, index=list(USAGE_TARGETS))
    total_dataset = 0.0
    total_rows = n_sess_seen = multi_cell_sessions = 0
    month_totals = []
    outages = pd.read_csv(out / "ground_truth" / "outages.csv", parse_dates=["start", "end"])

    for f in files:
        tag = f.stem.split("_")[1]
        m0 = pd.Timestamp(tag + "-01")
        m1 = m0 + pd.offsets.MonthBegin(1)
        df = pd.read_parquet(f)
        total_rows += len(df)

        # 1. schema
        names_ok = list(df.columns) == [c for c, _ in SCHEMA]
        ck.add(C_SCHEMA, names_ok, "column names/order differ" if not names_ok else "")
        if not names_ok:
            sys.exit(f"{f.name}: wrong columns {list(df.columns)}")
        bad = [f"{c}={df[c].dtype}" for c, k in SCHEMA if not dtype_ok(df[c], k)]
        ck.add(C_SCHEMA, not bad, f"{tag}: wrong dtypes {bad}" if bad else "")
        nulls = int(df.isna().sum().sum())
        ck.add(C_SCHEMA, nulls == 0, f"{tag}: {nulls} nulls" if nulls else "")
        for col, allowed in ALLOWED.items():
            vals = set(df[col].unique().astype(str))
            ck.add(C_SCHEMA, vals <= allowed, f"{tag}: {col} has {vals - allowed}" if vals - allowed else "")
        grid_ok = (df.timestamp.min() >= m0 and df.timestamp.max() < m1
                   and (df.timestamp.dt.minute % 15 == 0).all() and (df.timestamp.dt.second == 0).all())
        ck.add(C_SCHEMA, grid_ok, "" if grid_ok else f"{tag}: timestamps off the 15-min grid or outside the month")
        rsrp_ok = df.rsrp_dbm.between(-140, -44).all()
        ck.add(C_SCHEMA, rsrp_ok, "" if rsrp_ok else f"{tag}: rsrp_dbm out of range")

        # 2. sessions
        sid = id_numbers(df.session_id, "S", 9)
        dev = id_numbers(df.device_id, "D", 6)
        ck.add(C_SESSION, sid is not None and dev is not None, f"{tag}: bad id format" if sid is None or dev is None else "")
        q15 = pd.Timedelta(minutes=15)
        n_bad = int((~((df.session_start <= df.timestamp + q15) & (df.session_end >= df.timestamp))).sum())
        ck.add(C_SESSION, n_bad == 0, f"{tag}: {n_bad} rows outside their session" if n_bad else "")
        stricter = ((df.session_start < df.timestamp + q15) & (df.session_end > df.timestamp)
                    & (df.session_end > df.session_start)).all()
        ck.add(C_SESSION, stricter, "" if stricter else f"{tag}: bucket does not overlap session")
        ck.add(C_SESSION, df.active_sec.between(1, 900).all())
        overlap = (np.minimum(df.session_end, df.timestamp + q15)
                   - np.maximum(df.session_start, df.timestamp)).dt.total_seconds()
        ck.add(C_SESSION, (df.active_sec <= overlap).all())
        s = pd.DataFrame({"sid": sid, "dev": dev, "start": df.session_start, "end": df.session_end,
                          "svc": df.service_type.cat.codes, "cell": df.cell_id.cat.codes})
        n_cells_per = s[["sid", "cell"]].drop_duplicates().sid.value_counts()
        multi_cell_sessions += int((n_cells_per > 1).sum())
        ck.add(C_SESSION, n_cells_per.max() <= 2)
        u = s[["sid", "dev", "start", "end", "svc"]].drop_duplicates()
        n_dup = int(u.sid.duplicated().sum())
        ck.add(C_SESSION, n_dup == 0, f"{tag}: {n_dup} session_ids with differing attributes" if n_dup else "")
        u = u.drop_duplicates("sid")
        old = u[seen[u.sid.values]]
        if len(old):   # must be an exact continuation of a session carried over from the month before
            merged = old.merge(carried, how="left", indicator=True)
            ck.add(C_SESSION, (merged._merge == "both").all(), "" if (merged._merge == "both").all()
                   else f"{tag}: session_id reused across months")
        n_sess_seen += len(u) - len(old)
        seen[u.sid.values] = True
        carried = u[u.end > m1].copy()
        # a device never has two sessions in the same bucket
        pairs = pd.DataFrame({"dev": dev, "ts": df.timestamp, "sid": sid}).drop_duplicates()
        clash = int(pairs.duplicated(["dev", "ts"]).sum())
        ck.add(C_EXTRA, clash == 0, f"{tag}: {clash} device-buckets with two sessions" if clash else "")

        # 3. duplicates
        key = pd.DataFrame({"d": dev, "c": df.cell_id.cat.codes, "t": df.timestamp})
        n_dup = int(key.duplicated().sum())
        ck.add(C_DUP, n_dup == 0, f"{tag}: {n_dup} duplicates" if n_dup else "")

        # 4. usage
        mb = df.dl_mb.astype("float64") + df.ul_mb.astype("float64")
        usage = usage.add(mb.groupby(df.device_type, observed=True).sum(), fill_value=0)
        total_dataset += float(mb.sum())
        month_totals.append((tag, float(mb.sum())))

        # derived and static columns
        rate = mb * 8 / df.active_sec
        ck.add(C_EXTRA, np.allclose(rate, df.avg_rate_mbps, rtol=1e-4, atol=1e-6))
        ck.add(C_EXTRA, (df.dl_mb >= 0).all() and (df.ul_mb >= 0).all() and (mb > 0).all())
        static = df[["cell_id", "site_id", "band", "bandwidth_mhz", "capacity_mbps", "lat", "lon",
                     "area_type"]].drop_duplicates()
        ck.add(C_EXTRA, not static.cell_id.duplicated().any() and
               (static.cell_id.astype(str) == static.site_id.astype(str) + "_" +
                static.cell_id.astype(str).str.split("_").str[-1]).all())
        for o in outages[(outages.end > m0) & (outages.start < m1)].itertuples():
            n_in = int(((df.cell_id == o.cell_id) & (df.timestamp >= o.start) & (df.timestamp < o.end)).sum())
            ck.add(C_EXTRA, n_in == 0, f"{tag}: rows inside an outage of {o.cell_id}" if n_in else "")
        print(f"checked {f.name}: {len(df):,} rows ({time.time() - t0:.0f}s)", flush=True)
        del df, s, u, key, pairs, mb, rate

    ck.add(C_SCHEMA, total_rows == cfg["dataset_rows"], f"{total_rows:,} rows")
    ck.add(C_SESSION, True, f"{n_sess_seen:,} sessions, {multi_cell_sessions:,} with rows on two cells")

    # 4. usage per device
    counts = devices.device_type.value_counts()
    usage_rows = []
    for t, (lo, hi) in USAGE_TARGETS.items():
        per_day = usage[t] / (counts.get(t, 0) * n_days) if counts.get(t, 0) else np.nan
        ok = lo <= per_day <= hi
        ck.add(C_USAGE, ok, f"{t}: {per_day:,.2f} MB/day")
        usage_rows.append((t, int(counts.get(t, 0)), per_day, lo, hi, ok))

    # cell_view
    cv = pd.read_parquet(out / "cell_view_all.parquet")
    ck.add(C_TOTAL, list(cv.columns) == CV_COLUMNS, "cell_view columns differ" if list(cv.columns) != CV_COLUMNS else "")
    total_cv = float(cv.traffic_mb.sum())
    diff = abs(total_cv - total_dataset) / total_dataset
    ck.add(C_TOTAL, diff <= 1e-4, f"relative difference {diff:.2e}")
    full_grid = (len(cv) == len(cells) * n_slots and not cv.duplicated(["timestamp", "cell_id"]).any()
                 and cv.timestamp.min() == start and cv.timestamp.max() == end - pd.Timedelta(minutes=15)
                 and cv.cell_id.nunique() == len(cells))
    ck.add(C_TOTAL, full_grid, f"{len(cv):,} rows = {len(cells)} cells x {n_slots:,} slots" if full_grid else "grid incomplete")
    monthly = [pd.read_parquet(p, columns=["traffic_mb"]).traffic_mb.sum()
               for p in sorted((out / "cell_view").glob("cell_view_*.parquet"))]
    ck.add(C_TOTAL, len(monthly) == len(files) and np.allclose(monthly, [v for _, v in month_totals], rtol=1e-4))

    # outage slots are exactly the NaN slots
    expected_nan = 0
    mask = np.zeros(len(cv), bool)
    cell_str = cv.cell_id.astype(str).values
    for o in outages.itertuples():
        mask |= (cell_str == o.cell_id) & (cv.timestamp >= o.start).values & (cv.timestamp < o.end).values
        expected_nan += int((o.end - o.start) / pd.Timedelta(minutes=15))
    traffic_cols = ["traffic_mb", "dl_mb", "ul_mb", "active_devices", "avg_rsrp_dbm", "load_pct"]
    ck.add(C_EXTRA, all((cv[c].isna().values == mask).all() for c in traffic_cols) and mask.sum() == expected_nan,
           f"{len(outages)} outages = {int(mask.sum())} NaN slots")
    ck.add(C_EXTRA, not cv.drop(columns=traffic_cols).isna().any().any())
    del cell_str

    info = cells.set_index("cell_id")
    cv["area"] = pd.Categorical(info.area_type.reindex(cv.cell_id.cat.categories).values[cv.cell_id.cat.codes])
    cv["hour"] = cv.timestamp.dt.hour.astype(np.int8)
    cv["weekday"] = cv.timestamp.dt.dayofweek.astype(np.int8)

    # 6. peak hour
    normal_wd = cv[(cv.period == "normal") & (cv.special_day == "none") & (cv.weekday < 5)]
    ramadan = cv[cv.period == "ramadan"]
    peaks = {}
    for label, part, allowed in [("normal weekdays", normal_wd, {20, 21}), ("Ramadan", ramadan, {22})]:
        if len(part):
            prof = part.groupby("hour").traffic_mb.mean()
            peaks[label] = int(prof.idxmax())
            ck.add(C_PEAK, peaks[label] in allowed, f"{label}: peak hour {peaks[label]:02d}:00-{peaks[label] + 1:02d}:00")
        else:
            ck.add(C_PEAK, True, f"{label}: not present in this run")

    # 7. zero slots
    valid = cv[cv.traffic_mb.notna()]
    zero = (valid.traffic_mb == 0).groupby(valid.cell_id, observed=True).mean()
    zero_area = (valid.traffic_mb == 0).groupby(valid.area, observed=True).mean()
    urban_cells = zero[zero.index.astype(str).isin(info.index[info.area_type == "urban"])]
    ck.add(C_ZERO, len(urban_cells) > 0 and urban_cells.max() < 0.10,
           f"urban overall {zero_area.get('urban', np.nan):.2%}, worst urban cell {urban_cells.max():.2%}")

    # 8. load
    load = valid.groupby("area", observed=True).load_pct.agg(["mean", lambda x: x.quantile(0.95), "max"])
    load.columns = ["mean", "p95", "max"]
    ck.add(C_LOAD, valid.load_pct.max() < 1.0, f"overall max {valid.load_pct.max():.3f}")

    # sanity: seasonal-naive MASE on the last 2 weeks
    wide = cv.pivot(index="timestamp", columns="cell_id", values="traffic_mb")
    err = (wide - wide.shift(7 * 96)).abs()
    test_start = end - pd.Timedelta(days=14)
    test, train = err[err.index >= test_start], err[err.index < test_start]
    mase_cells = test.mean() / train.mean()
    mase = float(mase_cells.mean())
    naive_mae = float(test.stack().mean())
    del wide, err

    # event uplift: event window vs the same cell and time of week 1-2 weeks around it (no event, no outage)
    events = pd.read_csv(out / "ground_truth" / "events.csv", parse_dates=["start", "end"])
    series = {c: g.set_index("timestamp") for c, g in
              cv[cv.cell_id.astype(str).isin(events.cell_id)].groupby(cv.cell_id.astype(str))}
    uplifts = []
    for e in events.itertuples():
        g = series[e.cell_id]
        win = pd.date_range(e.start, e.end, freq="15min", inclusive="left")
        win = win[win < end]
        now = g.traffic_mb.reindex(win).values
        refs = []
        for w in (-2, -1, 1, 2):
            r = g.reindex(win + pd.Timedelta(weeks=w))
            if r.traffic_mb.notna().all() and (r.local_event == "none").all() \
                    and (r.period.astype(str).values == g.period.reindex(win).astype(str).values).all():
                refs.append(r.traffic_mb.values)
        if refs and not np.isnan(now).any():
            uplifts.append(now.sum() / np.mean(refs, axis=0).sum() - 1)

    # figures
    figdir = ROOT / "reports" / "figures"
    figdir.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({"figure.dpi": 110, "axes.grid": True, "grid.alpha": 0.25, "axes.spines.top": False,
                         "axes.spines.right": False, "lines.linewidth": 1.3, "font.size": 9})
    days = cv[["timestamp", "period", "special_day"]].drop_duplicates("timestamp")
    days = days[days.timestamp == days.timestamp.dt.normalize()].set_index("timestamp")    # one row per day

    def week_of(period):
        for monday in days.index[days.index.dayofweek == 0]:
            w = days.loc[monday:monday + pd.Timedelta(days=6)]
            if len(w) == 7 and (w.period == period).all() and (w.special_day == "none").all():
                return monday
        return None

    weeks = {"normal": week_of("normal"), "ramadan": week_of("ramadan")}
    mean_cell = valid.groupby("cell_id", observed=True).traffic_mb.mean()
    figures = []
    for color, area in zip(COLORS, ["urban", "suburban", "campus"]):
        pool = info[(info.area_type == area) & (info.band != "42")]
        if "is_venue" in pool and (~pool.is_venue).any():
            pool = pool[~pool.is_venue]
        if not len(pool):
            pool = info[info.area_type == area]
        if not len(pool):
            continue
        ranked = mean_cell[mean_cell.index.astype(str).isin(pool.index)].sort_values()
        cid = str(ranked.index[len(ranked) // 2])
        g = cv[cv.cell_id == cid].set_index("timestamp")
        avail = [(k, v) for k, v in weeks.items() if v is not None]
        fig, axes = plt.subplots(len(avail), 1, figsize=(11, 2.6 * len(avail)), sharey=True, squeeze=False)
        for ax, (label, monday) in zip(axes[:, 0], avail):
            w = g.loc[monday:monday + pd.Timedelta(days=7, minutes=-15)]
            ax.plot(w.index, w.traffic_mb, color=color)
            ax.set_title(f"{area} cell {cid} - {label} week from {monday:%Y-%m-%d (%a)}", loc="left")
            ax.set_ylabel("MB per 15 min")
            ax.xaxis.set_major_formatter(matplotlib.dates.DateFormatter("%a %d"))
        fig.tight_layout()
        name = f"{args.run}_week_{area}.png"
        fig.savefig(figdir / name)
        plt.close(fig)
        figures.append((f"{area.title()} cell {cid}", name))

    hourly = valid.groupby(["hour", "period"], observed=True).traffic_mb.mean().unstack("period")
    fig, ax = plt.subplots(figsize=(11, 4))
    for color, style, p in zip(COLORS, ["-", "--", "-.", ":"], ["normal", "ramadan", "summer", "school_break"]):
        if p in hourly.columns:
            ax.plot(hourly.index, hourly[p], style, color=color, label=p, linewidth=2)
    ax.set_xticks(range(24))
    ax.set_xlabel("hour of day (local)")
    ax.set_ylabel("mean MB per cell per 15 min")
    ax.set_title("Mean hourly profile per period (all days of the period)", loc="left")
    ax.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(figdir / f"{args.run}_hourly_profile.png")
    plt.close(fig)

    # report
    def size_mb(paths):
        return sum(p.stat().st_size for p in paths) / 1e6

    cv_files = sorted((out / "cell_view").glob("*.parquet"))
    all_ok = all(i["ok"] for i in ck.items.values())
    L = [f"# Validation report: {args.run}", "",
         f"**Result: {'ALL CHECKS PASS' if all_ok else 'SOME CHECKS FAIL'}**", "",
         f"- Period {cfg['start']} to {cfg['end']} ({n_days} days), {len(cells)} cells, "
         f"{cfg['devices']:,} devices, seed {cfg['seed']}",
         f"- Output folder: `{cfg['out']}`; generated {cfg['generated_on']}",
         f"- Generation run time: {cfg['run_seconds']:,.0f} s; validation run time: {time.time() - t0:,.0f} s", "",
         "## Checks (section 8)", "", "| check | result | detail |", "|---|---|---|"]
    for name, item in ck.items.items():
        L.append(f"| {name} | {'PASS' if item['ok'] else 'FAIL'} | {'; '.join(item['details'][:8])} |")
    L += ["", "## Row counts and file sizes", "", "| output | files | rows | size (MB) |", "|---|---|---|---|",
          f"| dataset (raw/) | {len(files)} | {total_rows:,} | {size_mb(files):,.1f} |",
          f"| cell_view/ | {len(cv_files)} | {len(cv):,} | {size_mb(cv_files):,.1f} |",
          f"| cell_view_all.parquet | 1 | {len(cv):,} | {size_mb([out / 'cell_view_all.parquet']):,.1f} |", "",
          f"Sessions with rows: {n_sess_seen:,}; sessions with a handover (generated): "
          f"{cfg['handover_sessions']:,}.", "", "| month | dataset rows |", "|---|---|"]
    L += [f"| {m} | {n:,} |" for m, n in cfg["dataset_rows_by_month"].items()]
    L += ["", "## Fallbacks and data sources used", ""]
    L += [f"- {x}" for x in cfg["fallbacks"]] or ["- none"]
    L += [f"- {cfg['weather']}",
          "- Calendar: config/calendar.yaml. Religious dates and school breaks are still marked 'verify' there.",
          "- Devices, sessions and usage are fully synthetic.", "",
          "## Assumptions", "",
          "- capacity_mbps = bandwidth_mhz x 7.5 (FDD bands 1/3/20) or x 5.5 (TDD band 42), rounded down.",
          "- No subscriber weight column (decided): each device is one user, so loads are low.",
          "- A device has at most one session per 15-min bucket (a clashing session is shifted later).",
          "- Start-hour profile follows the device's home area; work cells are used on non-weekend, non-holiday days. "
          "Phones whose home cell is on campus also work there.",
          "- Campus cells: half of phone/tablet sessions are dropped on weekends and holidays, "
          "plus the summer (-60%) and school-break (-50%) traffic factors.",
          f"- Coastal cell = longitude >= {cfg['params']['coastal_lon_min']} (crude rule, for the summer effect).",
          "- Band-42 cells host the routers and also get phones/tablets/IoT at a reduced weight "
          f"({cfg['params']['band42_weight_non_router']}).",
          "- Outage slots are NaN in all six traffic/radio columns of cell_view.",
          "- All effect sizes and hourly profiles are in `config/run_%s.json`." % args.run, "",
          "## Average daily usage per device", "",
          "| device type | devices | MB per device per day | target (MB) | result |", "|---|---|---|---|---|"]
    L += [f"| {t} | {n:,} | {v:,.2f} | {lo:,} - {hi:,} | {'PASS' if ok else 'FAIL'} |"
          for t, n, v, lo, hi, ok in usage_rows]
    L += ["", "## load_pct per area type (fraction of capacity; 1.0 = full)", "",
          "| area | cells | mean | p95 | max | zero-slot share |", "|---|---|---|---|---|---|"]
    n_area = info.area_type.value_counts()
    L += [f"| {a} | {n_area.get(a, 0)} | {r['mean']:.4f} | {r['p95']:.4f} | {r['max']:.4f} | {zero_area[a]:.2%} |"
          for a, r in load.iterrows()]
    L += ["", "## Ground truth injected", "",
          f"- Outages: {cfg['n_outages']}; anomalies: {cfg['n_anomalies']}; events: {cfg['n_events']} "
          f"(venue cells: {', '.join(cfg['venue_cells'])})."]
    if uplifts:
        L.append(f"- Measured event uplift vs the same cell and time 1-2 weeks away: median {np.median(uplifts):+.0%}, "
                 f"middle half {np.percentile(uplifts, 25):+.0%} to {np.percentile(uplifts, 75):+.0%} "
                 f"over {len(uplifts)} events (injected target +30% to +80%; single events are noisy).")
    L += ["", "## Sanity number: seasonal-naive (lag 1 week), last 2 weeks", "",
          f"- MASE (mean over cells, scaled by the in-sample lag-1-week error before the test window): **{mase:.3f}** "
          f"(median cell {mase_cells.median():.3f}); MAE {naive_mae:,.1f} MB per 15 min."]
    if args.run == "pilot":
        L.append("- In the pilot the test window and the history contain Ramadan, Eid and a school break, "
                 "so this number is only a plumbing check.")
    L += ["", "## Mean hourly profile per period (MB per cell per 15 min)", "",
          f"![hourly profile](figures/{args.run}_hourly_profile.png)", "",
          "| hour | " + " | ".join(hourly.columns.astype(str)) + " |",
          "|---|" + "---|" * len(hourly.columns)]
    L += [f"| {h:02d} | " + " | ".join(f"{v:,.1f}" for v in row) + " |" for h, row in zip(hourly.index, hourly.values)]
    L += ["", "## One week per area type", ""]
    for title, name in figures:
        L += [f"### {title}", "", f"![{title}](figures/{name})", ""]
    report = ROOT / "reports" / f"report_{args.run}.md"
    report.write_text("\n".join(L) + "\n", encoding="utf-8")
    for name, item in ck.items.items():
        print(f"{'PASS' if item['ok'] else 'FAIL'}  {name} | {'; '.join(item['details'][:6])}")
    print(f"report written: {report}")
    sys.exit(0 if all_ok else 1)


if __name__ == "__main__":
    main()
