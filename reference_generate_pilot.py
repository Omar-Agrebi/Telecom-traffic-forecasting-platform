# Reference prototype (pilot). Its known issues are fixed in generate.py. Do not run it for the full dataset.
import numpy as np, pandas as pd, datetime as dt, os, time
t0 = time.time()
rng = np.random.default_rng(42)
OUT = "data/pilot"; os.makedirs(OUT, exist_ok=True)
N_CELLS, N_DEV, DAYS = 20, 2000, 59            # 1 Feb - 31 Mar 2026
DAY0 = pd.Timestamp("2026-02-01")
dates = [dt.datetime(2026, 2, 1) + dt.timedelta(days=i) for i in range(DAYS + 1)]

# ---- calendar and weather (per day / hour) ----
RAM0, RAM1 = dt.datetime(2026, 2, 18), dt.datetime(2026, 3, 19)
PERIOD = np.array(["ramadan" if RAM0 <= d <= RAM1 else "normal" for d in dates], dtype=object)
SPECIAL = np.array(["eid" if (d.month == 3 and d.day in (20, 21)) else "none" for d in dates], dtype=object)
CAL = np.where(SPECIAL == "eid", 1.1, 1.0)
H = np.arange(24)
base = np.array([11.0 if d.month == 2 else 15.0 for d in dates])
WTEMP = base[:, None] + 4 * np.sin(2 * np.pi * (H[None, :] - 9) / 24) + rng.normal(0, 1.2, (DAYS + 1, 24))
rainday = rng.random(DAYS + 1) < 0.2
wet = rainday[:, None] & (H[None, :] >= 12) & (H[None, :] <= 20) & (rng.random((DAYS + 1, 24)) < 0.5)
WRAIN = np.round(np.where(wet, rng.exponential(1.0, (DAYS + 1, 24)), 0.0), 1)

# ---- cells (synthetic placeholders for the pilot) ----
AREAS = np.array(["urban", "suburban", "rural", "campus"]); AREA_P = np.array([0.45, 0.35, 0.12, 0.08])
AREA_DEM = {"urban": 1.3, "suburban": 1.0, "rural": 0.6, "campus": 1.1}
AREA_RSRP = {"urban": -88, "suburban": -94, "rural": -100, "campus": -90}
AREA_DL = {"urban": 50, "suburban": 30, "rural": 15, "campus": 45}
AREA_COV = {"urban": "4G+", "suburban": "4G", "rural": "4G", "campus": "4G+"}
CAP = {10: 75, 15: 110, 20: 150}
rows = []
for i in range(N_CELLS):
    a = str(rng.choice(AREAS, p=AREA_P)); bw = int(rng.choice([10, 15, 20]))
    rows.append(dict(cell_id=f"{900+i}_1", site_id=900+i, band=int(rng.choice([1, 3, 20, 42])),
        bandwidth_mhz=bw, capacity_mbps=CAP[bw],
        lat=round(36.80 + rng.uniform(0, 0.12), 5), lon=round(10.05 + rng.uniform(0, 0.20), 5),
        area_type=a, zone_coverage=AREA_COV[a], zone_dl_mbps=round(AREA_DL[a] * rng.uniform(0.8, 1.2), 1),
        rsrp_base=round(AREA_RSRP[a] + rng.normal(0, 2), 1)))
cdf = pd.DataFrame(rows)
cell_index = {c: i for i, c in enumerate(cdf.cell_id)}

# ---- devices ----
DEV_TYPES = np.array(["smartphone", "tablet", "router", "iot"])
DEV_TYPE = rng.choice(DEV_TYPES, size=N_DEV, p=[0.75, 0.08, 0.06, 0.11])
w = np.array([AREA_DEM[a] for a in cdf.area_type]); w = w / w.sum()
HOME = rng.choice(N_CELLS, size=N_DEV, p=w); WORK = rng.choice(N_CELLS, size=N_DEV, p=w)
DT_SESS = {"smartphone": 6.0, "tablet": 2.0, "router": 4.0, "iot": 1.5}
DT_RATE = {"smartphone": 1.0, "tablet": 1.1, "router": 1.0, "iot": 1.0}
SVC_NAMES = ["video", "social", "web", "messaging", "gaming", "fwa_mixed", "telemetry"]
SVC_ARR = np.array(SVC_NAMES, dtype=object)
SVC_IDX = {s: i for i, s in enumerate(SVC_NAMES)}
RATE = np.array([3.5, 1.2, 0.8, 0.15, 0.4, 6.0, 0.02])   # Mbps while active
FRAC = np.array([0.85, 0.5, 0.35, 0.15, 0.7, 0.6, 0.3])  # share of time active
ULS = np.array([0.05, 0.15, 0.10, 0.5, 0.4, 0.1, 0.8])   # uplink share
MED = np.array([20, 10, 5, 2, 35, 45, 1.0])              # median session minutes
MIX = {"smartphone": (["video", "social", "web", "messaging", "gaming"], [0.3, 0.25, 0.2, 0.15, 0.1]),
       "tablet": (["video", "web", "gaming"], [0.6, 0.3, 0.1]),
       "router": (["fwa_mixed"], [1.0]), "iot": (["telemetry"], [1.0])}

# ---- events (about 3% of cell-days, 19:00-23:00) ----
EV_NAME = np.full((N_CELLS, DAYS + 1), "none", dtype=object)
EV_S = np.zeros((N_CELLS, DAYS + 1), int); EV_E = np.zeros((N_CELLS, DAYS + 1), int)
for c in range(N_CELLS):
    for d in range(DAYS):
        if rng.random() < 0.03:
            EV_NAME[c, d] = str(rng.choice(["match", "concert", "festival"])); EV_S[c, d] = 19; EV_E[c, d] = 23

# ---- hourly profiles (share of daily sessions per hour) ----
NORM_P = np.array([0.3,0.2,0.15,0.1,0.1,0.15,0.3,0.6,0.9,1.0,1.0,1.0,1.1,1.0,0.9,0.9,1.0,1.1,1.2,1.4,1.7,1.8,1.5,0.8])
RAM_P = np.array([0.5,0.4,0.3,0.15,0.1,0.1,0.15,0.2,0.3,0.4,0.5,0.6,0.7,0.6,0.6,0.7,0.8,1.0,1.3,1.6,2.0,2.4,2.8,2.0])
PROF = {"normal": NORM_P / NORM_P.sum(), "ramadan": RAM_P / RAM_P.sum()}

# ---- pass 1: sessions ----
SD, SC, SV, ST, DUR, BO, RM = [], [], [], [], [], [], []
for di in range(DAYS):
    wk = dates[di].weekday() >= 5
    p = PROF[PERIOD[di]]
    for dev in range(N_DEV):
        dtp = DEV_TYPE[dev]
        n = rng.poisson(DT_SESS[dtp])
        if n == 0:
            continue
        names, probs = MIX[dtp]; probs = np.array(probs)
        for _ in range(n):
            hour = int(rng.choice(24, p=p))
            c = int(WORK[dev]) if (dtp == "smartphone" and not wk and 9 <= hour <= 16 and rng.random() < 0.4) else int(HOME[dev])
            svc = SVC_IDX[names[int(rng.choice(len(names), p=probs))]]
            st = di * 86400 + hour * 3600 + int(rng.integers(0, 3600))
            dur = min(120.0, float(rng.lognormal(np.log(MED[svc]), 0.5))) * 60
            boost = 1.3 if (EV_NAME[c, di] != "none" and EV_S[c, di] <= hour < EV_E[c, di]) else 1.0
            SD.append(dev); SC.append(c); SV.append(svc); ST.append(st); DUR.append(dur)
            BO.append(boost); RM.append(DT_RATE[dtp])
SD, SC, SV = np.array(SD), np.array(SC), np.array(SV)
ST = np.array(ST, float); EN = ST + np.array(DUR); BO = np.array(BO); RM = np.array(RM)
S = len(SD)
print(f"sessions: {S:,} ({time.time()-t0:.0f}s)")

# ---- pass 2: split sessions into 15-min buckets (vectorised) ----
b0 = np.floor(ST / 900) * 900
NB = np.ceil((EN - b0) / 900).astype(int)
rep = np.repeat(np.arange(S), NB)
offs = np.cumsum(NB) - NB
k = np.arange(NB.sum()) - np.repeat(offs, NB)
b = b0[rep] + 900 * k
ov = np.minimum(EN[rep], b + 900) - np.maximum(ST[rep], b)
act = np.maximum(1, np.minimum(ov, np.round(ov * FRAC[SV[rep]] * rng.uniform(0.8, 1.15, len(b)))))
dayi = (b // 86400).astype(int); hh = ((b % 86400) // 3600).astype(int)
keep = dayi < DAYS
rep, b, act, dayi, hh = rep[keep], b[keep], act[keep], dayi[keep], hh[keep]
svc = SV[rep]; cell = SC[rep]
rain = WRAIN[dayi, hh]
tot = act * RATE[svc] * RM[rep] / 8 * rng.lognormal(0, 0.1, len(b)) * CAL[dayi] \
      * np.where(rain > 0, 1.05, 1.0) * BO[rep]
ul = tot * ULS[svc]; dl = tot - ul
ev_on = (hh >= EV_S[cell, dayi]) & (hh < EV_E[cell, dayi])
local_event = np.where(ev_on, EV_NAME[cell, dayi], "none")
rsrp = np.clip(np.round(cdf.rsrp_base.values[cell] + rng.normal(0, 3, len(b))), -140, -44).astype(int)

cattr = cdf.drop(columns=["rsrp_base"]).iloc[cell].reset_index(drop=True)
df = pd.DataFrame({
    "timestamp": DAY0 + pd.to_timedelta(b, unit="s"),
    "session_id": [f"S{x:07d}" for x in rep],
    "device_id": [f"D{x:05d}" for x in SD[rep]],
    "device_type": DEV_TYPE[SD[rep]],
    "session_start": DAY0 + pd.to_timedelta(ST[rep], unit="s"),
    "session_end": DAY0 + pd.to_timedelta(EN[rep], unit="s"),
    "service_type": SVC_ARR[svc],
    "dl_mb": np.round(dl, 2), "ul_mb": np.round(ul, 2), "active_sec": act.astype(int),
    "avg_rate_mbps": np.round((dl + ul) * 8 / act, 2), "rsrp_dbm": rsrp,
})
df = pd.concat([df, cattr], axis=1)
df["special_day"] = SPECIAL[dayi]; df["period"] = PERIOD[dayi]
df["local_event"] = local_event; df["temperature_c"] = np.round(WTEMP[dayi, hh], 1); df["precip_mm"] = rain
for col in ["device_type", "service_type", "area_type", "zone_coverage", "special_day", "period", "local_event"]:
    df[col] = df[col].astype("category")
print(f"dataset rows: {len(df):,} ({time.time()-t0:.0f}s)")

# ---- cell_view: full cell x 15-min grid, empty slots = 0 ----
slots = pd.date_range(DAY0, periods=DAYS * 96, freq="15min")
g = pd.DataFrame({"cell_id": np.repeat(cdf.cell_id.values, len(slots)),
                  "timestamp": np.tile(slots.values, N_CELLS)})
agg = df.groupby(["cell_id", "timestamp"], observed=True).agg(
    dl_mb=("dl_mb", "sum"), ul_mb=("ul_mb", "sum"),
    active_devices=("device_id", "nunique"), avg_rsrp_dbm=("rsrp_dbm", "mean")).reset_index()
cv = g.merge(agg, on=["cell_id", "timestamp"], how="left")
for col in ["dl_mb", "ul_mb", "active_devices"]:
    cv[col] = cv[col].fillna(0)
rsrp_map = cdf.set_index("cell_id").rsrp_base
cv["avg_rsrp_dbm"] = cv["avg_rsrp_dbm"].fillna(cv.cell_id.map(rsrp_map)).round(1)
cv["dl_mb"] = cv.dl_mb.round(2); cv["ul_mb"] = cv.ul_mb.round(2)
cv["traffic_mb"] = (cv.dl_mb + cv.ul_mb).round(2)
cap_map = cdf.set_index("cell_id").capacity_mbps
cv["load_pct"] = (cv.traffic_mb * 8 / (cv.cell_id.map(cap_map) * 900)).round(5)
di_c = (cv.timestamp.dt.normalize() - DAY0).dt.days.values
hh_c = cv.timestamp.dt.hour.values; ci_c = cv.cell_id.map(cell_index).values
cv["special_day"] = SPECIAL[di_c]; cv["period"] = PERIOD[di_c]
cv["local_event"] = np.where((hh_c >= EV_S[ci_c, di_c]) & (hh_c < EV_E[ci_c, di_c]), EV_NAME[ci_c, di_c], "none")
cv["temperature_c"] = np.round(WTEMP[di_c, hh_c], 1); cv["precip_mm"] = WRAIN[di_c, hh_c]
cv = cv[["timestamp", "cell_id", "traffic_mb", "dl_mb", "ul_mb", "active_devices", "avg_rsrp_dbm", "load_pct",
         "special_day", "period", "local_event", "temperature_c", "precip_mm"]]
print(f"cell_view rows: {len(cv):,} ({time.time()-t0:.0f}s)")

# ---- sanity checks ----
print("\nzero share in cell_view:", round((cv.traffic_mb == 0).mean(), 3))
print("sessions per device per day:", round(S / (N_DEV * DAYS), 2))
print("buckets per session:", round(len(df) / S, 2))
hourly = (cv.assign(hour=cv.timestamp.dt.hour).groupby(["period", "hour"]).traffic_mb.mean().unstack(0))
print("mean traffic per cell-hour, peak hour by period:")
print(hourly.idxmax().to_string())
print("mean MB per cell-day by period:", cv.assign(d=cv.timestamp.dt.normalize()).groupby(["period", "d"]).traffic_mb.sum().groupby("period").mean().round(0).to_dict())
print("load_pct max:", cv.load_pct.max(), " mean:", round(cv.load_pct.mean(), 5))

# ---- save ----
df.to_parquet(f"{OUT}/pilot_dataset.parquet", index=False)
cv.to_parquet(f"{OUT}/pilot_cell_view.parquet", index=False)
cv.to_csv(f"{OUT}/pilot_cell_view.csv", index=False)
cdf.to_csv(f"{OUT}/pilot_cells.csv", index=False)
print("\nsaved:", {f: os.path.getsize(f"{OUT}/{f}") // 1024 for f in os.listdir(OUT)}, "KB")
print(f"total time {time.time()-t0:.0f}s")
