# Validation report: full

**Result: ALL CHECKS PASS**

- Period 2025-11-01 to 2026-10-31 (365 days), 100 cells, 10,000 devices, seed 42
- Output folder: `data`; generated 2026-11-27T23:27:10
- Generation run time: 87 s; validation run time: 124 s

## Checks (section 8)

| check | result | detail |
|---|---|---|
| Columns exactly as section 3 (names, order, dtypes, allowed values); no nulls | PASS | 12 monthly files, expected 12; 42,171,026 rows |
| session_id unique per session, one device each; times consistent; 1 <= active_sec <= 900 | PASS | 26,499,086 sessions, 1,027,511 with rows on two cells |
| Extra: derived columns, outage slots and ground truth consistent | PASS | 110 outages = 1595 NaN slots |
| No duplicate (device_id, cell_id, timestamp) rows | PASS |  |
| Average daily usage per device inside targets | PASS | smartphone: 384.06 MB/day; tablet: 240.96 MB/day; router: 6,488.17 MB/day; iot: 0.32 MB/day |
| cell_view total = dataset total (0.01%) and cell_view grid complete | PASS | relative difference 8.18e-16; 3,504,000 rows = 100 cells x 35,040 slots |
| Peak hour: normal weekdays 20:00-22:00; Ramadan 22:00-23:00 | PASS | normal weekdays: peak hour 21:00-22:00; Ramadan: peak hour 22:00-23:00 |
| Zero slots below 10% for every urban cell | PASS | urban overall 0.97%, worst urban cell 1.64% |
| load_pct maximum below 1.0 | PASS | overall max 0.930 |

## Row counts and file sizes

| output | files | rows | size (MB) |
|---|---|---|---|
| dataset (raw/) | 12 | 42,171,026 | 1,102.4 |
| cell_view/ | 12 | 3,504,000 | 103.3 |
| cell_view_all.parquet | 1 | 3,504,000 | 103.2 |

Sessions with rows: 26,499,086; sessions with a handover (generated): 1,028,525.

| month | dataset rows |
|---|---|
| 2025-11 | 3,464,972 |
| 2025-12 | 3,584,495 |
| 2026-01 | 3,583,145 |
| 2026-02 | 3,228,489 |
| 2026-03 | 3,572,155 |
| 2026-04 | 3,470,979 |
| 2026-05 | 3,577,086 |
| 2026-06 | 3,469,730 |
| 2026-07 | 3,586,573 |
| 2026-08 | 3,575,284 |
| 2026-09 | 3,474,223 |
| 2026-10 | 3,583,895 |

## Fallbacks and data sources used

- Cells: data/input/cells.csv missing - 100 SYNTHETIC cells in Greater Tunis.
- nPerf: data/input/nperf_zones.csv missing - zone_coverage and zone_dl_mbps are PLACEHOLDERS (area default, +/-20% noise per site).
- Open-Meteo archive: 14 of 14 grid points (0 downloaded in this run, 14 read from cache, 0 missing hourly values filled).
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
- All effect sizes and hourly profiles are in `config/run_full.json`.

## Average daily usage per device

| device type | devices | MB per device per day | target (MB) | result |
|---|---|---|---|---|
| smartphone | 7,800 | 384.06 | 250 - 600 | PASS |
| tablet | 600 | 240.96 | 200 - 500 | PASS |
| router | 500 | 6,488.17 | 4,000 - 12,000 | PASS |
| iot | 1,100 | 0.32 | 0.1 - 2 | PASS |

## load_pct per area type (fraction of capacity; 1.0 = full)

| area | cells | mean | p95 | max | zero-slot share |
|---|---|---|---|---|---|
| campus | 5 | 0.0250 | 0.0816 | 0.3234 | 4.74% |
| rural | 16 | 0.0320 | 0.1061 | 0.3307 | 2.19% |
| suburban | 37 | 0.0488 | 0.1864 | 0.5712 | 1.76% |
| urban | 42 | 0.0706 | 0.2608 | 0.9303 | 0.97% |

## Ground truth injected

- Outages: 110; anomalies: 36; events: 145 (venue cells: 200039_1, 200032_2, 200012_2, 200035_2).
- Measured event uplift vs the same cell and time 1-2 weeks away: median +61%, middle half +31% to +79% over 141 events (injected target +30% to +80%; single events are noisy).

## Sanity number: seasonal-naive (lag 1 week), last 2 weeks

- MASE (mean over cells, scaled by the in-sample lag-1-week error before the test window): **1.028** (median cell 1.023); MAE 332.1 MB per 15 min.

## Mean hourly profile per period (MB per cell per 15 min)

![hourly profile](figures/full_hourly_profile.png)

| hour | normal | ramadan | summer | school_break |
|---|---|---|---|---|
| 00 | 572.9 | 1,297.0 | 781.7 | 630.7 |
| 01 | 367.3 | 954.9 | 505.2 | 431.9 |
| 02 | 228.2 | 533.7 | 315.8 | 274.9 |
| 03 | 149.4 | 460.1 | 193.7 | 178.5 |
| 04 | 115.6 | 437.7 | 134.4 | 122.9 |
| 05 | 142.5 | 257.1 | 136.5 | 120.2 |
| 06 | 245.0 | 184.1 | 205.6 | 178.0 |
| 07 | 413.3 | 213.6 | 339.5 | 297.6 |
| 08 | 570.3 | 289.8 | 493.7 | 431.1 |
| 09 | 658.8 | 373.2 | 603.1 | 539.2 |
| 10 | 707.2 | 431.4 | 694.5 | 622.8 |
| 11 | 749.9 | 477.0 | 760.8 | 692.0 |
| 12 | 776.2 | 488.4 | 829.3 | 725.3 |
| 13 | 763.2 | 471.6 | 827.9 | 723.5 |
| 14 | 752.6 | 464.1 | 844.0 | 744.9 |
| 15 | 758.0 | 460.7 | 871.0 | 771.6 |
| 16 | 781.3 | 445.8 | 894.1 | 782.7 |
| 17 | 817.5 | 402.9 | 921.9 | 804.6 |
| 18 | 858.2 | 448.0 | 917.3 | 834.8 |
| 19 | 986.8 | 796.9 | 1,051.3 | 953.4 |
| 20 | 1,123.7 | 1,219.7 | 1,185.2 | 1,067.2 |
| 21 | 1,231.7 | 1,478.3 | 1,286.2 | 1,155.2 |
| 22 | 1,135.1 | 1,715.1 | 1,289.7 | 1,088.7 |
| 23 | 862.3 | 1,587.5 | 1,077.7 | 878.8 |

## One week per area type

### Urban cell 200044_1

![Urban cell 200044_1](figures/full_week_urban.png)

### Suburban cell 200030_2

![Suburban cell 200030_2](figures/full_week_suburban.png)

### Campus cell 200028_1

![Campus cell 200028_1](figures/full_week_campus.png)

