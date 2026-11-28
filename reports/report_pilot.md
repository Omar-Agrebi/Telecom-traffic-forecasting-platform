# Validation report: pilot

**Result: ALL CHECKS PASS**

- Period 2026-02-01 to 2026-03-31 (59 days), 20 cells, 2,000 devices, seed 42
- Output folder: `data/pilot`; generated 2026-11-27T23:25:37
- Generation run time: 3 s; validation run time: 4 s

## Checks (section 8)

| check | result | detail |
|---|---|---|
| Columns exactly as section 3 (names, order, dtypes, allowed values); no nulls | PASS | 2 monthly files, expected 2; 1,351,481 rows |
| session_id unique per session, one device each; times consistent; 1 <= active_sec <= 900 | PASS | 850,450 sessions, 30,845 with rows on two cells |
| Extra: derived columns, outage slots and ground truth consistent | PASS | 4 outages = 58 NaN slots |
| No duplicate (device_id, cell_id, timestamp) rows | PASS |  |
| Average daily usage per device inside targets | PASS | smartphone: 368.38 MB/day; tablet: 225.39 MB/day; router: 6,118.15 MB/day; iot: 0.30 MB/day |
| cell_view total = dataset total (0.01%) and cell_view grid complete | PASS | relative difference 2.08e-16; 113,280 rows = 20 cells x 5,664 slots |
| Peak hour: normal weekdays 20:00-22:00; Ramadan 22:00-23:00 | PASS | normal weekdays: peak hour 21:00-22:00; Ramadan: peak hour 22:00-23:00 |
| Zero slots below 10% for every urban cell | PASS | urban overall 0.64%, worst urban cell 0.90% |
| load_pct maximum below 1.0 | PASS | overall max 0.514 |

## Row counts and file sizes

| output | files | rows | size (MB) |
|---|---|---|---|
| dataset (raw/) | 2 | 1,351,481 | 35.9 |
| cell_view/ | 2 | 113,280 | 3.7 |
| cell_view_all.parquet | 1 | 113,280 | 3.7 |

Sessions with rows: 850,450; sessions with a handover (generated): 30,891.

| month | dataset rows |
|---|---|
| 2026-02 | 639,362 |
| 2026-03 | 712,119 |

## Fallbacks and data sources used

- Cells: data/input/cells.csv missing - 20 SYNTHETIC cells in Greater Tunis.
- nPerf: data/input/nperf_zones.csv missing - zone_coverage and zone_dl_mbps are PLACEHOLDERS (area default, +/-20% noise per site).
- Open-Meteo archive: 6 of 6 grid points (0 downloaded in this run, 6 read from cache, 0 missing hourly values filled).
- Calendar: config/calendar.yaml. Religious dates and school breaks are still marked 'verify' there.
- Devices, sessions and usage are fully synthetic.

## Assumptions

- capacity_mbps = bandwidth_mhz x 7.5 (FDD bands 1/3/20) or x 5.5 (TDD band 42), rounded down.
- No subscriber weight column (decided): each device is one user, so loads are low.
- A device has at most one session per 15-min bucket (a clashing session is shifted later).
- Start-hour profile follows the device's home area; work cells are used on non-weekend, non-holiday days. Phones whose home cell is on campus also work there.
- Campus cells: half of phone/tablet sessions are dropped on weekends and holidays, plus the summer (-60%) and school-break (-50%) traffic factors.
- Coastal cell = longitude >= 10.27 (crude rule, for the summer effect).
- Band-42 cells host the routers and also get phones/tablets/IoT at a reduced weight (0.35).
- Outage slots are NaN in all six traffic/radio columns of cell_view.
- All effect sizes and hourly profiles are in `config/run_pilot.json`.

## Average daily usage per device

| device type | devices | MB per device per day | target (MB) | result |
|---|---|---|---|---|
| smartphone | 1,560 | 368.38 | 250 - 600 | PASS |
| tablet | 120 | 225.39 | 200 - 500 | PASS |
| router | 100 | 6,118.15 | 4,000 - 12,000 | PASS |
| iot | 220 | 0.30 | 0.1 - 2 | PASS |

## load_pct per area type (fraction of capacity; 1.0 = full)

| area | cells | mean | p95 | max | zero-slot share |
|---|---|---|---|---|---|
| campus | 2 | 0.0297 | 0.1017 | 0.2448 | 2.83% |
| rural | 3 | 0.0354 | 0.1124 | 0.2671 | 1.38% |
| suburban | 5 | 0.0642 | 0.2249 | 0.5139 | 1.42% |
| urban | 10 | 0.0559 | 0.1939 | 0.4994 | 0.64% |

## Ground truth injected

- Outages: 4; anomalies: 1; events: 17 (venue cells: 200007_3, 200006_1, 200004_1, 200008_2).
- Measured event uplift vs the same cell and time 1-2 weeks away: median +53%, middle half +42% to +58% over 14 events (injected target +30% to +80%; single events are noisy).

## Sanity number: seasonal-naive (lag 1 week), last 2 weeks

- MASE (mean over cells, scaled by the in-sample lag-1-week error before the test window): **1.089** (median cell 1.085); MAE 363.3 MB per 15 min.
- In the pilot the test window and the history contain Ramadan, Eid and a school break, so this number is only a plumbing check.

## Mean hourly profile per period (MB per cell per 15 min)

![hourly profile](figures/pilot_hourly_profile.png)

| hour | normal | ramadan | school_break |
|---|---|---|---|
| 00 | 547.0 | 1,252.8 | 589.5 |
| 01 | 350.1 | 926.2 | 431.6 |
| 02 | 216.0 | 517.0 | 282.0 |
| 03 | 146.0 | 446.7 | 178.4 |
| 04 | 113.2 | 413.0 | 113.1 |
| 05 | 128.0 | 265.5 | 113.7 |
| 06 | 224.9 | 183.5 | 189.7 |
| 07 | 380.2 | 193.3 | 281.1 |
| 08 | 541.7 | 282.8 | 413.3 |
| 09 | 620.5 | 367.8 | 529.8 |
| 10 | 680.1 | 421.4 | 617.3 |
| 11 | 714.4 | 447.5 | 696.7 |
| 12 | 756.0 | 471.7 | 709.1 |
| 13 | 724.2 | 446.4 | 725.2 |
| 14 | 723.9 | 453.0 | 726.3 |
| 15 | 744.3 | 449.4 | 733.7 |
| 16 | 757.1 | 423.7 | 740.8 |
| 17 | 770.8 | 405.9 | 787.8 |
| 18 | 797.2 | 456.4 | 806.0 |
| 19 | 929.3 | 784.3 | 928.9 |
| 20 | 1,079.2 | 1,206.0 | 1,060.2 |
| 21 | 1,176.2 | 1,450.4 | 1,163.7 |
| 22 | 1,041.1 | 1,681.7 | 1,005.4 |
| 23 | 776.1 | 1,541.6 | 820.9 |

## One week per area type

### Urban cell 200008_1

![Urban cell 200008_1](figures/pilot_week_urban.png)

### Suburban cell 200005_1

![Suburban cell 200005_1](figures/pilot_week_suburban.png)

### Campus cell 200003_2

![Campus cell 200003_2](figures/pilot_week_campus.png)

