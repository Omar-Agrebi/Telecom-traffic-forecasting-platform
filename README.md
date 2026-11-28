# Telecom traffic forecasting platform (Orange Tunisia internship)

A web platform that benchmarks time-series forecasting models on mobile network traffic per cell, plus the generator
of the synthetic dataset it runs on. The platform also does forecasting, capacity alerts, long-term capacity planning
and anomaly detection.

- Author: Omar (intern, Orange Tunisia). Internship topic: time-series forecasting models for telecommunications.
- The dataset rules are summarised in [section 4](#4-the-dataset). REST details: [`app/backend/API.md`](app/backend/API.md)
  and the interactive docs at `/docs` when the API runs.
- All times are Tunisia local time (UTC+1, no daylight saving), stored as naive timestamps.

---

## Contents

1. [What it is and why](#1-what-it-is-and-why)
2. [Quick start](#2-quick-start)
3. [Repository layout](#3-repository-layout)
4. [The dataset](#4-the-dataset)
5. [The platform, page by page](#5-the-platform-page-by-page)
6. [Models](#6-models)
7. [Evaluation methodology](#7-evaluation-methodology)
8. [Results so far](#8-results-so-far)
9. [Forecast mode and capacity alerts](#9-forecast-mode-and-capacity-alerts)
10. [Capacity planning and anomaly detection: methods](#10-capacity-planning-and-anomaly-detection-methods)
11. [API reference (summary)](#11-api-reference-summary)
12. [Configuration, storage, caching and performance](#12-configuration-storage-caching-and-performance)
13. [Testing and quality](#13-testing-and-quality)
14. [Limitations, known issues and open decisions](#14-limitations-known-issues-and-open-decisions)
15. [Glossary](#15-glossary)

---

## 1. What it is and why

Operators size their networks from traffic forecasts. The question is which kind of model to trust: a simple
seasonal-naive rule, classical statistics (ARIMA, ETS, Prophet), gradient-boosted trees, neural networks, or a
pre-trained foundation model used without training. This project answers it with a fair benchmark. Every model gets
the same cells, the same history, the same leakage-safe covariates and the same rolling-origin backtest folds, and is
scored with the same metrics against the seasonal-naive baseline. Orange did not provide real data, so the project
builds its own dataset: public network data where it exists (cell positions and bands, coverage and speed maps,
weather, the Tunisian calendar) and synthetic devices, sessions and usage for the rest (section 4). The simulated
effects are kept small and documented, so that no model family is favoured by construction.

![Home page: network KPI dashboard](docs/images/home.png)
*Home page: network KPIs for the last 7 days compared with the 7 before, network health and the latest benchmark.*

### How the pieces fit together

```mermaid
flowchart LR
    subgraph Sources["Inputs"]
        W["Open-Meteo weather<br/>(real)"]
        C["Tunisian calendar<br/>(real)"]
        K["Cells and coverage<br/>(synthetic placeholders)"]
    end
    G["generate.py<br/>synthetic devices,<br/>sessions and usage"]
    D[("dataset<br/>device x cell x 15 min")]
    V[("cell_view<br/>cell x 15 min")]
    subgraph Platform["Platform (app/)"]
        API["FastAPI backend<br/>+ SQLite"]
        WK["Worker<br/>backtests and forecasts"]
        M["Models<br/>baseline, ARIMA/ETS, Prophet,<br/>LightGBM/XGBoost, LSTM/GRU,<br/>N-BEATSx, PatchTST, Chronos"]
        UI["React web app<br/>12 pages"]
    end
    W --> G
    C --> G
    K --> G
    G --> D --> V
    V --> API
    API <--> WK
    WK --> M
    API <--> UI
```

### Tour of the pages

| page | route | what you do there |
|---|---|---|
| Home | `/` | Network KPI dashboard (last 7 days vs the 7 before), datasets, latest experiments, latest benchmark result |
| Data | `/data` | Map of cells coloured by a metric; patterns, load, effects, data-quality, cell-explorer, device and validation tabs; upload a dataset |
| New experiment | `/experiments/new` | Wizard: dataset, target, cells, frequency, windows, models, preset, covariates, missing data, estimated run time |
| Experiments | `/experiments` | List of experiments with status, best model, run time |
| Run | `/experiments/:id/run` | Live progress per model and fold, log, ETA, cancel |
| Results | `/experiments/:id` | KPI strip, key findings, leaderboard, diagnostics tabs, explainability, segments, forecast charts, exports |
| Compare | `/compare` | Two or more experiments side by side, with the change against a reference |
| Anomaly detection | `/anomalies` | Detectors scored against the injected anomalies and outages |
| Forecast & alerts | `/forecast` | Forward forecast with P10/P90 bands, capacity-risk heatmap, alerts, CSV/HTML export |
| Capacity planning | `/capacity` | Months until each cell reaches its capacity threshold, what-if scenarios, recommended actions |
| Methodology | `/methodology` | Data pipeline, simulated effects, models, evaluation and glossary, for readers who have not seen the code |
| Settings | `/settings` | Calendar (read-only), data sources and their status, library versions, hardware |

Shell features: command palette (`Ctrl+K` or `/`), keyboard shortcuts (`?` shows them; `g` then `h` Home, `d` Data,
`n` New experiment, `e` Experiments, `c` Compare, `f` Forecast, `m` Methodology, `p` Capacity planning,
`a` Anomalies, `s` Settings; inactive while typing in a field), breadcrumbs, toasts, loading skeletons, light and
dark themes, and print styles so any page can be saved as PDF from the browser print dialog.

---

## 2. Quick start

Tested on Windows 10 with Python 3.11 (app), Node 20+, and an NVIDIA RTX 2060 Super (the GPU is optional: deep
models and Chronos fall back to the CPU).

### 2.1 Install

From the project root (`D:\data ismail`), with [`uv`](https://docs.astral.sh/uv/):

```powershell
uv venv app/.venv --python 3.11
# PyTorch with CUDA 12.6 (use the CPU wheel instead if you have no NVIDIA GPU)
uv pip install --python app/.venv/Scripts/python.exe torch==2.14.1 --index-url https://download.pytorch.org/whl/cu126
uv pip install --python app/.venv/Scripts/python.exe -r app/backend/requirements-app.txt
cd app/frontend; npm install; cd ../..
```

`app/backend/requirements-app.txt` pins the versions verified together (pandas 3.1.1, statsforecast 2.0.2,
mlforecast 1.0.2, neuralforecast 3.4.0, lightgbm 4.7.0, xgboost 3.2.0, prophet 1.5.0, chronos-forecasting 2.3.2,
fastapi 0.165.0, ...). Exact transitive pins are in `app/backend/requirements-app.lock.txt`.
Chronos-Bolt weights (`amazon/chronos-bolt-small`) are downloaded once from the Hugging Face Hub on first use.

### 2.2 Generate the dataset (once)

The generator only needs the small root `requirements.txt` (numpy, pandas, pyarrow, requests, matplotlib, pyyaml),
Python 3.10+:

```powershell
pip install -r requirements.txt
python generate.py --preset pilot     # 20 cells, 2,000 devices, 2026-02-01..2026-03-31, written to data/pilot/
python generate.py --preset full      # 100 cells, 10,000 devices, 2025-11-01..2026-10-31, written to data/
python generate.py --cells 50 --devices 5000 --start 2026-01-01 --months 3 --seed 42 --out data/custom
python validate.py --run full         # re-runs the checks on existing output, rewrites reports/report_full.md
```

The full run took 87 s plus 124 s of validation on this machine. The platform reads `data/cell_view_all.parquet`;
if it is missing, the API still starts and tells you to run `python generate.py --preset full`.

### 2.3 Run the platform

```powershell
.\scripts\dev.ps1        # opens three windows: API, worker, frontend
```

- UI: <http://localhost:5173>
- API: <http://127.0.0.1:8000>, interactive OpenAPI docs at <http://127.0.0.1:8000/docs>

Or start the three processes yourself, from `app/backend` (API and worker) and `app/frontend`:

```powershell
../.venv/Scripts/python.exe -m uvicorn forecast_platform.api.app:app --port 8000   # API
../.venv/Scripts/python.exe -m forecast_platform.worker                            # job worker (add --once to drain the queue and exit)
npm run dev                                                                        # Vite dev server, proxies /api to :8000
```

The worker must be running for experiments and forecasts to progress: the API only queues them.

### 2.4 Command-line benchmark and forecast (no UI)

From `app/backend`:

```powershell
# quick demo: 10 cells, 7 origins, fast presets, about 6 min; writes leaderboard.csv, forecasts.parquet, report.html
../.venv/Scripts/python.exe -m forecast_platform.cli benchmark --config configs/quick_demo.yaml --out ../../storage/cli_runs/quick_demo --report
# standard: all 100 cells, 28 origins, weekly refit (1-2 h)
../.venv/Scripts/python.exe -m forecast_platform.cli benchmark --config configs/standard.yaml --out ../../storage/cli_runs/standard --report
# options: --models seasonal_naive,lightgbm  --n-cells 5  --name my_run
# forward forecast with capacity alerts
../.venv/Scripts/python.exe -m forecast_platform.cli forecast --model lightgbm+cov --horizon 24 --threshold 0.8
```

`scripts/demo.ps1` runs the quick demo with the HTML report (same as `make demo`).

### 2.5 Tests

```powershell
.\scripts\test.ps1       # backend pytest + frontend type-check and build
```

or separately: `../.venv/Scripts/python.exe -m pytest -q tests` in `app/backend`, and `npm run build` /
`npm run lint` in `app/frontend`. A `Makefile` (targets `setup dev api worker web test lint demo standard build`)
does the same on machines with GNU make; `make` is not installed on the development machine, which is why the
`scripts/*.ps1` files exist.

---

## 3. Repository layout

```
traffic-forecasting/
├── README.md                 this file
├── generate.py               synthetic dataset generator (all simulation parameters in PARAMS)
├── validate.py               re-runs the dataset checks and writes reports/report_<run>.md
├── reference_generate_pilot.py  earlier prototype, kept for reference (not used)
├── requirements.txt          generator dependencies
├── Makefile                  setup / dev / test / lint / demo / standard / build
├── scripts/                  dev.ps1, demo.ps1, test.ps1 (Windows equivalents of the make targets)
├── config/
│   ├── calendar.yaml         Tunisian holidays, Eid, Ramadan, summer, school breaks (religious dates marked "verify")
│   └── run_full.json, run_pilot.json   every parameter used by each generator run
├── docs/schema_example.xlsx  40 illustrative rows of the schema plus a data dictionary
├── docs/images/             screenshots used in this README (re-create with scripts/capture_screenshots.sh)
├── reports/                  report_full.md, report_pilot.md, figures/*.png (dataset validation reports)
├── data/                     generated dataset (see section 4.5); large files are git-ignored
├── storage/                  platform runtime state (git-ignored): app.db, experiments, forecasts, caches, CLI runs
└── app/
    ├── .venv/                app virtual environment (Python 3.11)
    ├── backend/
    │   ├── API.md            REST reference written at milestone M6 (newer endpoints: see /docs and section 11)
    │   ├── configs/          quick_demo.yaml, standard.yaml (benchmark presets)
    │   ├── requirements-app.txt, requirements-app.lock.txt
    │   ├── tests/            pytest suite (106 tests)
    │   └── forecast_platform/
    │       ├── api/          FastAPI routers: system, datasets, experiments, forecasts, kpis, capacity, anomalies
    │       ├── core/         config.py: paths and settings (env vars FP_*)
    │       ├── db/           SQLModel tables Dataset, Experiment, Forecast on SQLite
    │       ├── data/         loaders, upload validation, resampling, calendar, weather, leakage-safe features, viz aggregations
    │       ├── models/       base contract, registry, baseline, statistical, prophet, ml, deep, foundation adapters
    │       ├── evaluation/   splits, backtest engine, metrics, segments, Diebold-Mariano, diagnostics, explain, anomaly
    │       ├── forecasting/  forecast mode, alerts, capacity planning
    │       ├── reports/      HTML reports (experiment and forecast)
    │       ├── worker.py     job worker (one job at a time)
    │       └── cli.py        benchmark / forecast commands
    └── frontend/             React 19 + Vite + TypeScript + Tailwind 4, ECharts 6, Leaflet
        └── src/
            ├── pages/        one file per page (12)
            ├── features/     page sections: data/, results/, capacity/, anomalies/, methodology/
            ├── components/   layout, charts, map, KPI tiles, risk heatmap, command palette, shortcuts, toasts, ui/
            ├── api/          typed client, React Query hooks, response types
            ├── lib/          formatting, alert severity, colours, fuzzy search, metrics helpers
            └── i18n/en.ts    every user-facing string (copy to fr.ts for a French UI)
```

---

## 4. The dataset

### 4.1 Real vs synthetic: what the current build actually contains

| part | intended source | what is in the current dataset |
|---|---|---|
| Cell positions, sites, bands, bandwidth | CellMapper export or OpenCelliD (MCC 605, MNC 01, LTE) | **Synthetic fallback.** `data/input/cells.csv` does not exist, so the generator created 100 cells in Greater Tunis (lat 36.70-36.95, lon 10.00-10.35), grouped into sites of 1-3 co-located cells on different bands. `data/cells.csv` flags them `is_synthetic=True`. |
| Zone coverage and download speed | nPerf maps (sampled per site, or typed by hand) | **Placeholders.** `data/input/nperf_zones.csv` does not exist: urban 4G+ about 50 Mbps, suburban 4G about 30, rural 4G about 15, campus 4G+ about 45, each with +/-20% noise. |
| Weather | Open-Meteo archive API | **Real.** Hourly `temperature_2m` and `precipitation`, one request per ~5 km grid point (14 points), cached in `data/weather/`. |
| Calendar | `config/calendar.yaml` | **Real** national holidays; religious dates (Eid al-Fitr, Eid al-Adha, Islamic New Year, Mawlid, Ramadan) and school breaks are approximate and marked "verify" in the file. |
| Devices, sessions, usage | none public (private operator data) | **Synthetic.** |

Nothing has been scraped from CellMapper or nPerf. Their terms of use have to be checked, and automated access
approved, before any fetcher is written (a project rule). Settings and Methodology in the UI say the same.

### 4.2 Main table `dataset` (27 columns)

One row = one device on one cell during one 15-minute bucket in which it used data. A 40-minute session gives
3-4 rows; a handover mid-session gives rows on two cells with the same `session_id`. Columns, in order:

| # | columns | notes |
|---|---|---|
| 1-7 | `timestamp, session_id, device_id, device_type, session_start, session_end, service_type` | device types smartphone, tablet, router, iot; services video, social, web, messaging, gaming, fwa_mixed, telemetry |
| 8-12 | `dl_mb, ul_mb, active_sec, avg_rate_mbps, rsrp_dbm` | usage in the bucket on that cell; `avg_rate_mbps = (dl_mb + ul_mb) x 8 / active_sec` |
| 13-22 | `site_id, cell_id, band, bandwidth_mhz, capacity_mbps, lat, lon, area_type, zone_coverage, zone_dl_mbps` | static cell attributes |
| 23-27 | `special_day, period, local_event, temperature_c, precip_mm` | calendar, events and weather |

Full build: 42,171,026 rows in 12 monthly Parquet files (1.1 GB), 26.5 M sessions, about 1.03 M with a handover.
No nulls. The generator works month by month with a carry-over buffer for sessions crossing midnight or a month end.

### 4.3 What the models read: `cell_view`

```mermaid
flowchart LR
    S["Session<br/>(one device, one service,<br/>start and end time)"] -->|"split into 15-min buckets<br/>and at handovers"| R["dataset rows<br/>device x cell x bucket"]
    R -->|"sum and count per cell and slot"| CV["cell_view<br/>traffic_mb, dl_mb, ul_mb,<br/>active_devices, avg_rsrp_dbm, load_pct"]
    CV -->|"resampled by the platform<br/>(15 min, hourly or daily)"| F["forecasting input"]
```

One row per cell per 15-minute slot over the whole period (full grid, 100 cells x 35,040 slots = 3,504,000 rows):

| column | rule |
|---|---|
| `traffic_mb` | sum of `dl_mb + ul_mb` (the default forecasting target) |
| `dl_mb`, `ul_mb` | sums |
| `active_devices` | number of distinct `device_id` |
| `avg_rsrp_dbm` | mean RSRP; the cell's base value when the slot is empty |
| `load_pct` | `traffic_mb x 8 / (capacity_mbps x 900)` (fraction of capacity, 1.0 = 100%) |
| `special_day, period, local_event, temperature_c, precip_mm` | as in the dataset |

Empty slots are 0; slots inside an injected outage are NaN (missing data, not zero). The validation report checks
that the cell_view total equals the dataset total (relative difference 8e-16) and that the grid is complete.

Capacity rule (an assumption): `capacity_mbps = bandwidth_mhz x 7.5` for FDD bands 1, 3, 20 and
`x 5.5` for TDD band 42 (20 MHz FDD = 150 Mbps, 20 MHz band 42 = 110 Mbps).

### 4.4 Simulated behaviour, effects and imperfections

Devices: smartphone 78%, tablet 6%, router 5%, IoT 11%, each with a home cell weighted by area demand; smartphones
also have a work cell (used 60% of the time on weekdays 09:00-17:00) and travel to a random cell in about 3% of
sessions. Routers sit on band-42 cells and never move; IoT never moves. Sessions per device per day are Poisson
(smartphone 8, tablet 2, router 6, IoT 6), with start hours drawn from profiles per period, weekday/weekend and
area type (evening peak around 21:00 on normal days; after-iftar rise, 22:00-23:00 peak and a small sahur bump
during Ramadan). About 12% of smartphone sessions in commute hours (3% otherwise) hand over to the nearest other site.

Multiplicative effects (all in `config/run_full.json`, kept modest on purpose):

| effect | size |
|---|---|
| growth trend | +1% per month |
| holidays and Eid | weekend-like profile, plus 5-10% |
| summer | coastal and urban cells +10%, campus cells -60% |
| school break | campus -50% |
| rain (precip > 0.2 mm in the hour) | +5% |
| temperature > 32 °C, 12:00-18:00 | +5% |
| local events (match, concert, festival, other) | extra visiting sessions and a rate boost: +30..80% for 3-4 h, on 3-5 venue cells, 1-3 per venue per month |

Imperfections, logged as ground truth and never as dataset columns:

| file | content | full build |
|---|---|---|
| `data/ground_truth/outages.csv` | about 0.3% of cell-days get a 1-6 h outage (no rows; NaN in cell_view) | 110 outages, 1,595 NaN slots |
| `data/ground_truth/anomalies.csv` | about 0.1% of cell-days get an unexplained 1-2 h spike (x2-3) | 36 anomalies |
| `data/ground_truth/events.csv` | every local event with cell, start, end, kind and uplift | 145 events |

Validation (all checks pass, `reports/report_full.md`): mean usage per device-day smartphone 384 MB (target
250-600), tablet 241 MB (200-500), router 6.5 GB (4-12 GB), IoT 0.32 MB (0.1-2); peak hour 21:00-22:00 on normal
weekdays and 22:00-23:00 in Ramadan; zero slots 0.97% on urban cells (< 10%); maximum load 0.93 (< 1.0).

Without a subscriber `weight` column each simulated device is one user, so cell loads stay low: p95 load is about
21% over the network and the busiest urban 15-minute slot reaches 93% (section 14).

### 4.5 Files

```
data/
  raw/dataset_YYYY-MM.parquet        27-column device table, one file per month
  cell_view/cell_view_YYYY-MM.parquet
  cell_view_all.parquet              the platform's main input (103 MB)
  cells.csv  devices.csv             static cell table (with is_synthetic, is_venue, rsrp_base_dbm, is_coastal) and devices
  ground_truth/outages.csv  anomalies.csv  events.csv
  weather/                           cached Open-Meteo archive responses
  pilot/                             output of the pilot preset
  input/templates/                   example input templates only (ignored by the generator)
```

---

## 5. The platform, page by page

The frontend is React 19 + TypeScript (Vite), Tailwind 4 with shadcn-style components, Apache ECharts for charts
(downsampled above about 5,000 points per series) and Leaflet with OpenStreetMap tiles for maps. Every string is in
`app/frontend/src/i18n/en.ts`. Hover a KPI title or chart title to see its definition in the UI.

### 5.1 Home (`/`)

**Network overview** (`GET /api/datasets/{id}/kpis`, `api/kpis.py`). The window is the last 7 days of the data
compared with the previous 7 days; each tile shows the value, the week-over-week change and, where available, a
30-day daily sparkline.

| KPI | exact definition |
|---|---|
| Total traffic | sum of `traffic_mb` over all cells in the last 7 days |
| Avg daily traffic / cell | total traffic / days in the window / number of cells |
| Uplink share | `ul_mb / (dl_mb + ul_mb)` (direction of change shown neutral) |
| Busy hour | hour of day with the highest mean network traffic (sum over cells per slot, averaged per hour), with that hour's share of the daily total |
| p95 load | 95th percentile of `load_pct` over all cell-slots in the window |
| Cells near capacity | cells whose own p95 `load_pct` in the window is above 0.70 (change shown as an absolute difference) |
| Active devices / slot | mean of `active_devices` over cell-slots; sub-line: peak concurrent devices = maximum over slots of the sum over cells |
| Avg RSRP | mean `avg_rsrp_dbm`; sub-line: share of slots below -105 dBm |
| Data availability | share of cell-slots where `traffic_mb` is not NaN (missing slots are outages) |

Below the tiles: **Load by area type** (p95 and peak load per area type, 70% line dashed), **busiest cells** (top 5
by 7-day traffic, with week-over-week change) and **fastest growing** (top 5 by week-over-week growth), a ground-truth
line (outages, anomalies and events in the last 7 days and in total), and **Latest benchmark**: the best model of the
most recent finished experiment, its MASE, WAPE, coverage and skill = `1 - MASE(best) / MASE(baseline)`, plus the
top 3 models. The page also lists datasets and the latest experiments, with "New experiment" and "Forecast" buttons.

Current values (built-in dataset, last 7 days ending 2026-10-31): 46,644,656 MB (about 46.6 TB) of traffic
(+0.5% week over week), uplink share 9.3%, busy hour 21:00 (7.9% of daily traffic), p95 load 22.1%, 0 cells near
capacity, 12.1 active devices per cell-slot, average RSRP -91.2 dBm, 99.97% availability.

### 5.2 Data (`/data`)

![Data, cell map](docs/images/data_map.png)
*Data, cell map: each cell coloured by a chosen metric (here p95 load) and sized by traffic.*

A dataset summary (cells, period, base frequency, missing share, rows, columns), then tabs. Aggregations come from
`data/viz.py` through `GET /api/datasets/{id}/viz/*` and are cached in memory.

| tab | what it shows and how to read it |
|---|---|
| Cell map | Cells on OpenStreetMap, coloured by area type, mean traffic, p95 load, average RSRP or nPerf coverage, optionally sized by traffic. Clicking selects a cell and shows its stats; the popup opens it in the explorer. |
| Patterns | **Hour x weekday heatmap**: mean traffic per cell per hourly slot; evening peaks and weekday/weekend differences show as colour. **Daily calendar**: mean traffic per cell and day over the whole year; triangles = holidays, diamonds = Eid, blue dots = days with a local event, a strip above shows Ramadan, summer and school breaks. Scope: all cells, one area type, or the cells you pick. |
| Load & capacity | **Box plot per area type** over 15-minute slots (box p25-p75, whiskers p5-p95, red diamond p99, pin = maximum); **load histogram** (share of slots per load level, log scale, by area type); **cells ranked by p95 load** (click to open). |
| Effects | **Hourly profile by period** (normal, Ramadan, summer, school break, holiday, Eid, normal weekday/weekend), as absolute traffic or share of the daily total. **Traffic vs temperature** and **traffic vs rain**: traffic divided by its typical level for the same cell, month, hour and weekday/weekend flag (1.0 = typical), binned by temperature (3 °C bins, all hours and 12-18 h) and by rain in the hour. |
| Data quality | Missing-slot share (mean over cells, worst cell), outage hours per day, a timeline with one row per cell (red bars = outages, amber diamonds = injected spikes), and a table of missing slots per cell. |
| Cell explorer | Time series of any column for one or more cells, with a zoom range, and overlays for periods, special days, local events and outages. |
| Device view | From two sampled raw months (2026-03 and 2026-09): usage per device-day by device type and by service (log-scale histogram, box with mean), and the true average usage in MB per active minute (sum of MB / sum of active minutes). Plus the **device and service mix**: traffic by hour of day per device type and per service, in GB per day or as shares. First call reads two raw months (about 10 s), then cached. |
| Validation | The validation report of the dataset (format, columns, inferred frequency, duplicates, gaps, NaN share, negative values, covariate classes). |

**Upload** (tab next to the summary): CSV or Parquet up to 500 MB, in series format (`timestamp`, `cell_id`, a
numeric target, optional covariates) or the 27-column raw format, which is aggregated to series format with the
cell_view rules. An optional cells file adds static columns. The validation report is shown before you accept the
dataset.

What the Effects tab shows on the built-in dataset: rain of 0.2-1 mm gives traffic 1.023 x typical and 1-3 mm
1.035 x (the generator adds +5% above 0.2 mm, diluted by hours that are only partly wet); the temperature curve is
flat within about +/-3%. Peak hour is 21:00 in normal periods and 22:00 in Ramadan and summer.


<details>
<summary>More Data page screenshots (patterns, load, effects, data quality)</summary>

**Patterns**: hour x weekday heatmap and a calendar of daily traffic with holidays, Eid, Ramadan, summer and school breaks marked.

![Patterns](docs/images/data_patterns.png)

**Load & capacity**: load distribution per area type and the cells ranked by p95 load.

![Load & capacity](docs/images/data_load.png)

**Effects**: hourly profile per period (normal, Ramadan, summer...) and the effect of temperature and rain.

![Effects](docs/images/data_effects.png)

**Data quality**: outages and anomalies on a timeline, and the missing-slot share per cell.

![Data quality](docs/images/data_quality.png)

</details>

### 5.3 New experiment (`/experiments/new`)

![New experiment wizard](docs/images/new_experiment.png)
*New experiment wizard: one-click presets, a step-by-step form and a run-time estimate.*

A wizard with eight steps: dataset and target (default `traffic_mb`); cells (all, by area type, on the map, from a
list, or a stratified subset of N cells); frequency (15 min, hourly, daily), horizon, step between origins, refit
interval, evaluation, validation and training windows; models grouped by family with their capabilities
(covariates, quantiles, global) and an estimated run time per model; preset (quick demo, standard, custom); covariates
(known-future, forecastable weather, past-only lags with a check that every lag is at least the horizon, static, and
the univariate-vs-covariates study); missing-data handling (leave NaN, linear, or seasonal interpolation: same slot one
week earlier); summary with the JSON sent to the API and the estimated total run time (`POST /api/estimate`, calibrated
from earlier runs in `storage/cache/model_timings.json`). October 2026 is the locked final test window and can only be
used by ticking "final evaluation".

### 5.4 Experiments and Run (`/experiments`, `/experiments/:id/run`)

The list shows status, best model and run time. The run page follows progress through server-sent events (falls back
to polling every 2 s): overall percent, per-model folds done, fit and predict time, last origin, log tail, elapsed time
and a linear ETA, and a Cancel button (takes effect between folds). A model that fails is marked failed with its error;
the others continue.

### 5.5 Results (`/experiments/:id`)

**KPI strip** (computed in the browser from the leaderboard, `features/results/insights.ts`):

| tile | definition |
|---|---|
| Best model | lowest MASE (mean of per-cell MASE) |
| Skill vs baseline | skill of the best model = `1 - MAE(model) / MAE(baseline)` on the same points |
| P10-P90 coverage | coverage of the best model (nominal 80%) |
| Beat the baseline | number of models with positive skill |
| Run time | experiment wall time, with the median fit + predict time per model |
| Efficient pick | the fastest model whose MASE is within 2% of the best |
| Well-calibrated | number of models whose coverage is within +/-5 percentage points of 80% |

**Key findings**: sentences written automatically from the numbers (best model and its skill, how many models beat the
baseline, best model per family, mean covariate gain per family, whether the lead of the best over the second is
significant by Diebold-Mariano, win rate against the baseline, error growth over the horizon, hardest hour and hardest
cell, calibration, over/under-confidence, bias, the efficient pick). One finding warns that, because every origin is
at 00:00, lead time and hour of day coincide, so the lead-time chart must be read together with the hour-of-day one.

A model filter (all, top 5 + baseline, best per family, or a custom set) applies to every chart. Tabs:

| tab | contents |
|---|---|
| Overview | Leaderboard (sortable by MASE, MAE, RMSE, WAPE, sMAPE, pinball, coverage, skill, median MASE, mean rank; any segment; baseline row highlighted, "beats baseline" badge, failed models listed with their reason), bar chart of the chosen metric with the MASE = 1 line, covariate-gain table |
| Error structure | Error by lead time (MASE, MAE, mean error or coverage per step ahead), MASE per forecast origin (stable lines = the ranking does not depend on the chosen days), error by hour of day and by weekday as heatmaps, absolute or relative to the baseline (< 1 = better than the baseline) |
| Uncertainty | Calibration bars (share of actuals below P10, inside P10-P90, above P90; a calibrated model shows about 10/80/10), pinball loss per quantile, table with mean band width and width relative to the mean actual |
| Robustness | Rank distribution over every (origin, cell) pair, head-to-head win-rate matrix (row beats column on this share of pairs; `*` = Diebold-Mariano p < 0.05), per-cell MASE box plot, hardest cells (by median MASE across models) |
| Bias | Mean error `p50 - y` as % of the mean actual (positive = over-forecast), and mean error per decile of the actual value (models usually over-forecast quiet hours and under-forecast busy ones) |
| Cost vs accuracy | MASE against fit + predict time (log scale); outlined points form the Pareto front (no other model is both faster and at least as accurate) |
| Segments | Metrics per segment: area type, period, special day, event hours, peak hours 19-23 h, horizon bucket, anomaly windows |
| Forecasts | Per-cell chart: history, actuals, P50 of the chosen models and their P10-P90 bands, with an origin selector |
| Explainability | LightGBM / XGBoost only (section 6.6) |

Exports: results bundle (CSV zip: leaderboard, covariate gain, metrics by segment, horizon and cell, configs), all
forecast points as one CSV, and a self-contained HTML report with figures.

Diagnostics come from `GET /api/experiments/{id}/diagnostics` (`evaluation/diagnostics.py`), computed from the stored
forecast points. They use the **pooled** scaled error (`mean of |y - p50| / scale` over the points of a group); the
leaderboard MASE averages per-cell MASE, so the two can differ slightly.

![Results overview](docs/images/results_overview.png)
*Results: KPI strip, automatically written key findings, then the diagnostic tabs.*

<details>
<summary>More Results screenshots (error structure, uncertainty, robustness, cost, explainability)</summary>

**Error structure**: error by lead time, MASE per forecast origin, and a model x hour-of-day heatmap.

![Error structure](docs/images/results_errors.png)

**Uncertainty**: how often actuals fall below P10, inside the band, or above P90, against the 10/80/10 target.

![Uncertainty](docs/images/results_uncertainty.png)

**Robustness**: rank distribution, win-rate matrix with Diebold-Mariano significance, per-cell error spread.

![Robustness](docs/images/results_robustness.png)

**Cost vs accuracy**: run time against MASE, with the Pareto front of models worth considering.

![Cost vs accuracy](docs/images/results_cost.png)

**Explainability**: which inputs LightGBM/XGBoost rely on (mean |SHAP|), and what the covariates add.

![Explainability](docs/images/results_explain.png)

</details>

### 5.6 Compare (`/compare`)

![Compare](docs/images/compare.png)
*Compare: two experiments side by side, with the change of each model against a reference.*

Pick two or more finished experiments and a reference. "At a glance" shows each experiment's best model and how many
models beat the baseline; a table gives the chosen metric per model and experiment with the change against the
reference (green = better, red = worse, best value per row in bold, a star on each experiment's best model; models not
run in an experiment show a dash); a chart shows the change against the reference; a settings table lists the
configuration differences.

### 5.7 Anomaly detection (`/anomalies`)

![Anomaly detection lab](docs/images/anomalies.png)
*Anomaly detection lab: detectors scored against the injected anomalies; thresholds chosen on the first half and scored on the second.*

KPIs (precision, recall, F1, alerts per day on the second half) for the best detector by first-half F1, a detector
comparison table, precision-recall curves (one point per threshold on the second half; the ring marks the threshold
chosen on the first half), outage detection, a list of detections (true, false, explained) with the cell's series
around the selected one (expected value and threshold band, injected anomaly in red, outage in grey, known event in
blue), a threshold slider and a caveat box. Method and numbers: sections 8.4 and 10.2.

### 5.8 Forecast & alerts (`/forecast`)

![Forecast & alerts](docs/images/forecast.png)
*Forecast & alerts: forecast KPIs and the capacity-risk heatmap (cells x future hours, coloured by P90 load).*

Form: model (default: best model of the latest experiment), horizon, load threshold (default 80%), optional cut-off,
optional number of cells, weather source (automatic, Open-Meteo forecast API, simulated). Results:

| element | definition |
|---|---|
| Peak traffic (all cells) | maximum over steps of the P50 summed over cells, and when it occurs |
| Highest P90 cell load | maximum P90 load of any cell at any step |
| Cells at risk (> threshold) | cells whose P90 load is above the threshold at any step |
| Uncertainty | mean P10-P90 band width relative to P50 |
| Capacity-risk heatmap | cells (sorted by risk) x future steps, coloured by P(load > threshold); follows the threshold slider (a what-if view recomputed from the stored quantiles) |
| Map | cells coloured by predicted peak P90 load |
| Alert table | per cell: severity, first crossing, steps over, peak time, peak P50 and P90 load, probability of exceeding; sortable |
| Forecast chart | traffic or load for the selected cell with P10-P90 band and the threshold line |

Severity: **critical** if the probability of exceeding is at least 50% or the P90 reaches 100% of capacity;
**warning** if the P90 crosses the threshold; **watch** if not, but the P90 peak is within 15% of the threshold;
otherwise **ok**. Exports: CSV zip (forecast, alerts, config) and an HTML report. The form keeps the settings of the
forecast on screen after submission.

### 5.9 Capacity planning (`/capacity`)

![Capacity planning](docs/images/capacity.png)
*Capacity planning: months until each cell reaches the threshold, with the projection fan chart for the selected cell.*

KPIs: cells at risk within 6 and 12 months, median time to exhaustion (with a trend-only value that extrapolates
beyond the horizon), worst cell, network p95 busy-hour load (95th percentile across cells of each cell's current
busy-hour p95 load, last 4 weeks), median growth per month. A table of cells by time to exhaustion (months, earliest
and latest crossing, growth per month, status: over now, < 6 months, 6-12 months, within the horizon, ok); a fan chart
per cell (weekly p95 busy-hour load, deseasonalised series, fitted trend, projection with P10-P90 band, threshold
line); a map coloured by months to exhaustion and sized by current load; a table by area type with the estimated
seasonal effects.

**What-if scenario** panel: planning horizon, extra subscriber growth per year (on top of each cell's trend),
**subscriber weight** (real subscribers per simulated device), event uplift at chosen cells, heat-wave/rain uplift on
every busy hour, extra bandwidth applied to no cell / cells at risk / all / chosen cells. It shows the base vs scenario
summary, a load-distribution histogram (base now, scenario now, scenario peak within the horizon), and one recommended
action per cell. The subscriber weight is a knob of this page only: it is **not** a dataset column (this is still an
open decision, see section 14). Method: section 10.1.

### 5.10 Methodology (`/methodology`) and Settings (`/settings`)

Methodology has five tabs (data pipeline, simulated effects, models, evaluation, glossary) with diagrams, written for
readers who have not seen the code, and a "Print / save as PDF" button. Settings shows `config/calendar.yaml` read-only,
the data sources and their status (Open-Meteo forecast and archive reachability, weather cache size, and a note that
cells and nPerf values are synthetic placeholders), library versions, CPU, RAM and GPU, and the theme.

---


<details>
<summary>Methodology page screenshots</summary>

**Data pipeline**: what is real, what is synthetic, and how data reaches the models.

![Data pipeline](docs/images/methodology.png)

**Models**: each family in plain language, with inputs, strengths and weaknesses.

![Models](docs/images/methodology_models.png)

**Evaluation**: the rolling-origin backtest diagram and the metric formulas.

![Evaluation](docs/images/methodology_eval.png)

</details>

## 6. Models

### 6.1 Common contract

Every model is an adapter registered in `models/registry.py` with its family, capabilities, quantile source,
library and two parameter presets (`fast`, `standard`). The engine calls `fit(train, static, cfg)` and
`predict(h, future_exog, quantiles, history)`; every adapter returns `unique_id, ds, p10, p50, p90`. The engine
enforces `p10 <= p50 <= p90` and clips forecasts at 0 when the target is never negative (same rule for every model).
A model whose library cannot be imported is listed as unavailable with the reason; one that fails is reported as
failed, never hidden.

Covariate-capable models run twice when the covariate study is on: `<model>` (univariate) and `<model>+cov`.

### 6.2 Families and variants

| family | models (registry name) | local/global | covariates | quantiles from | default training window |
|---|---|---|---|---|---|
| Baseline | seasonal naive, weekly (`seasonal_naive`) | local | no | empirical quantiles of in-sample seasonal-naive residuals | last 8 weeks |
| Statistical | AutoARIMA, daily season (`auto_arima`) | local (one model per cell) | yes | 80% prediction interval | last 8 weeks |
| Statistical | AutoETS, daily season (`auto_ets`) | local | no | 80% prediction interval | last 8 weeks |
| Statistical | Prophet (`prophet`) | local | yes | 80% uncertainty interval | last 8 weeks |
| Machine learning | LightGBM (`lightgbm`), XGBoost (`xgboost`) via mlforecast | global (one model for all cells) | yes | split-conformal intervals | full history |
| Deep learning | LSTM (`lstm`), GRU (`gru`), N-BEATSx (`nbeatsx`, optional), PatchTST (`patchtst`, optional) via neuralforecast | global | yes, except PatchTST | multi-quantile loss (MQLoss, level 80) | full history |
| Foundation | Chronos-Bolt small, zero-shot (`chronos_bolt`, optional) | global, no training | no | native quantiles | context of 512 steps |

Details per family:

- **Seasonal naive**: `y_hat(t) = y(t - m)` with m = one week of steps (one day as an option); an outage in last
  week's value falls back to two weeks back, then to the mean. Matches statsforecast's SeasonalNaive (tested).
- **AutoARIMA / AutoETS** (statsforecast): daily season (24 at hourly). A weekly SARIMA (m = 168) took more than
  10 minutes for one 8-week series, and statsforecast's ETS refuses seasons above 24. AutoARIMA uses
  `approximation=True` (about 8x faster, same accuracy on a test series). The covariate variant of AutoARIMA gets
  one-hot categoricals, weather and past-only lags; columns constant in a cell's training data are dropped. Between
  refits the fitted model is applied to the latest history without re-estimation. Series are fitted in parallel with
  joblib.
- **Prophet**: daily and weekly seasonality (its internal Fourier terms), yearly off because of the 8-week window.
  Covariate variant: every dynamic covariate as an extra regressor, categoricals one-hot. Between refits Prophet can
  only extrapolate its trend and seasonality; it cannot condition on the newest observations (documented limitation).
- **LightGBM / XGBoost** (mlforecast): target lags 1, 2, 3, 24, 48 and 168 at hourly, a rolling mean of lag 1 over
  one day, a same-hour rolling mean of the last 7 days, hour and day of week (minute at 15 min). The target is
  standardised per cell (`LocalStandardScaler`), so one model serves cells of very different sizes. Forecasting is
  recursive over the h steps. The `+cov` variant adds the known-future flags, weather, the past-only `*_lagK` columns
  and the static cell features. Quantiles: split-conformal intervals from a rolling cross-validation with `n_windows`
  one-day windows at the end of the training data (14 in `fast`, 28 in `standard`; 3 windows gave about 64% coverage
  of the nominal 80%, 14 gave 75%, 28 gave 77%).
- **LSTM / GRU / N-BEATSx / PatchTST** (neuralforecast, PyTorch Lightning): one global network, input window 7 days
  (168 steps at hourly), direct multi-step output, early stopping on the last 7 days of each series, `max_steps` 500
  (fast) or 1500 (standard), robust per-window scaler, GPU when available. Covariate variant: `futr_exog` (calendar and
  weather), `hist_exog` (past-only lags), `stat_exog` (static numeric and categorical). Between refits the trained
  network predicts from the latest history; since this round, predict passes only the last `input_size + 24` steps of
  each series, which gives the same result as the full history (checked by a test) and is faster (measured on the quick
  demo: about 1.7 s to 0.3 s per covariate variant).
- **Chronos-Bolt small**: no training; `fit` only loads the pipeline. Context = the last 512 steps of each series
  (left-padded with NaN when shorter); all series forecast in batches of 256, on the GPU when available.

### 6.3 Inputs (covariate classes)

| class | columns | how they are used |
|---|---|---|
| Known in advance | `is_weekend`, `special_day`, `period`, `local_event` (hour and weekday come from each model's own time index) | usable over the horizon; derived from the dates and `config/calendar.yaml`; events from the planned-events file |
| Forecastable | `temperature_c`, `precip_mm` | backtests: archive values plus forecast-like noise (temperature + N(0, 1.5 °C), precipitation x lognormal(0, 0.5)); forecast mode: Open-Meteo forecast API |
| Past-only | `active_devices`, `avg_rsrp_dbm` by default (also `load_pct`, `dl_mb`, `ul_mb` if chosen) | only as lags `<col>_lag<k>` with k >= horizon, so the value is always before the origin |
| Static | `area_type`, `band`, `zone_coverage`, `bandwidth_mhz`, `capacity_mbps`, `zone_dl_mbps` | per cell |

No sin/cos Fourier features are created (a project decision); Prophet's internal seasonality is allowed.

### 6.4 Categorical encoding per family

| family | encoding |
|---|---|
| AutoARIMA, Prophet | one-hot columns |
| LightGBM | native categorical features (pandas `category` dtype) |
| XGBoost | native categoricals (`enable_categorical=True`, `max_cat_to_onehot=8`) |
| LSTM, GRU, N-BEATSx | learned embeddings (`cat_exog_list`, neuralforecast 3.x); unseen categories map to the mean embedding; `cat_mode="onehot"` switches to one-hot |
| PatchTST, AutoETS, Chronos-Bolt, seasonal naive | no covariates |

### 6.5 Presets

| preset | file | cells | frequency, horizon | evaluation | refit | model parameters | measured run time |
|---|---|---|---|---|---|---|---|
| Quick demo | `app/backend/configs/quick_demo.yaml` | 10 (stratified by area type) | hourly, 24 | 7 daily origins 2026-09-24..30 | once | `fast` | 378 s for all 18 variants |
| Standard | `app/backend/configs/standard.yaml` | all 100 | hourly, 24 | 28 daily origins 2026-09-03..30 | weekly | `standard` | 17.5 min (ML family), 28 min (deep + foundation); the all-model run is not finished yet |
| Custom | wizard | any | 15 min, hourly or daily; any horizon | any window | any | `fast` or `standard` + overrides | estimated before running |

Both presets use `missing: seasonal`, seed 42 and the covariate study.

### 6.6 Explainability (LightGBM and XGBoost)

`evaluation/explain.py`. During the backtest each tree variant keeps the feature rows its booster saw at predict
time. After its last fold the engine records:

- **gain importance** from every fitted booster (one entry per refit, averaged, with its variation across fits);
- **native TreeSHAP** contributions (LightGBM `pred_contrib=True`, XGBoost `pred_contribs=True`, no `shap` package
  needed) from the last fitted booster on a seeded sample of up to 5,000 predicted rows.

Files: `storage/experiments/<id>/explain/explain.json` plus one Parquet sample per variant. Features are grouped
into target lags, rolling means, calendar, holidays/periods/events, weather, past-only covariates, static cell
features and other. The tab shows the top features by gain or mean |SHAP|, the share of each group (compare a model
with its `+cov` variant to see what the covariates take over from the lags), a dependence plot for one feature (each
dot = one predicted hour of one cell; colour = hour of day), and the mean |SHAP| or signed SHAP per group by hour of
day. Units: the boosters learn a per-cell standardised target, so SHAP values are in standard deviations of each
cell's traffic.

Experiments that ran before this existed can be explained after the fact with `POST /api/experiments/{id}/explain`
(the "Compute explanations" button): each tree variant is refitted once at its last refit origin on the same inputs
(without the conformal cross-validation) and re-predicts the folds that fit served. It is synchronous, a few seconds
per variant on the quick demo. Other families are not explained: statistical models are described by their parameters,
neural networks have no comparable per-feature attribution here, and the baseline only repeats last week.

### 6.7 Post-hoc ensembles

`evaluation/ensemble.py` builds four ensembles from the fold forecasts already stored in `forecasts.parquet`. No model
is refitted. They appear as extra leaderboard and diagnostics rows with family `ensemble` when `?ensembles=1` is passed.
The Results page sends that flag by default, and an "Include ensembles" checkbox turns them off.

| variant | combination |
|---|---|
| `ens_mean_top3` | mean of the P10/P50/P90 of the 3 best members |
| `ens_median_top3` | median of the 3 best members |
| `ens_all_median` | median over all non-baseline models |
| `ens_stacked` | weighted mean, weights proportional to 1 / MASE over all non-baseline models (inverse-error weighting, not a learned stacker) |

- **No leakage.** At origin `o`, member scores use only points with `origin < o` and `ds < o`, so targets not yet observed
  are excluded. The first origin has no history and falls back to equal weights over all non-baseline models (`fallback: true`).
  `tests/test_ensemble.py` perturbs future actuals and forecasts and checks that earlier weights and forecasts do not change.
- **Quantiles.** P10 and P90 are combined with the same weights as P50 (quantile averaging), then sorted so that
  P10 <= P50 <= P90 always holds.
- **Same scale.** Ensemble rows reuse the same `y` and MASE scale as single models, so the numbers are directly comparable.
- **Runtime.** An ensemble's run time is the sum of its members' times, because it needs all of them.
- **Not available** in the per-cell forecast chart, the exports or forecast mode.

---

## 7. Evaluation methodology

### 7.1 Rolling-origin backtest

`evaluation/splits.py` and `evaluation/backtest.py`.

```mermaid
gantt
    title Rolling-origin backtest (each origin forecasts the next 24 hours from data before it)
    dateFormat YYYY-MM-DD
    axisFormat %d %b
    section Origin 1
    history (training)   :done, 2026-08-06, 2026-09-03
    forecast 24 h        :crit, 2026-09-03, 1d
    section Origin 2
    history (training)   :done, 2026-08-07, 2026-09-04
    forecast 24 h        :crit, 2026-09-04, 1d
    section Origin 3
    history (training)   :done, 2026-08-08, 2026-09-05
    forecast 24 h        :crit, 2026-09-05, 1d
```

- An origin T means: the model may use observations with `ds < T` and forecasts `ds` in `[T, T + h x step)`.
- Origins run every `step` steps (default 24 h) over the evaluation window, **all at 00:00**, each predicting the next
  24 hourly steps. Models refit every `refit_every` steps (default 168 = weekly); between refits they predict from the
  latest history without retraining.
- Default windows on the built-in dataset: training from 2025-11-01, validation 2026-08-20..09-02, evaluation
  2026-09-03..09-30 (28 origins). October 2026 is a locked final test window, used only with `final_evaluation`.
- Training window limits per family (shown in the results): baseline, statistical and Prophet use the last 8 weeks;
  ML and deep models the full history; Chronos a context of 512 steps.
- Outage slots (NaN actuals) are always excluded from the metrics. Missing training values are handled per experiment
  (none, linear, or seasonal interpolation).
- Every experiment saves its full config, seeds, library versions and the data file hash in `config.json`.

### 7.2 Metrics

Computed per point `(cell, ds, origin)` for each model, with y the actual and f the P50 forecast:

| metric | formula |
|---|---|
| MAE | mean of `abs(y - f)` |
| RMSE | `sqrt(mean((y - f)^2))` |
| WAPE | `sum(abs(y - f)) / sum(abs(y))` (robust to zeros) |
| sMAPE | mean of `2 abs(y - f) / (abs(y) + abs(f))`, skipping points where both are 0 (range 0..2) |
| MASE | per cell: mean of `abs(y - f) / scale`; leaderboard value = mean over cells (median and mean rank also shown) |
| scale (MASE denominator) | in-sample MAE of the weekly seasonal-naive (`abs(y(t) - y(t - 168))`) over the 8 weeks before each origin, per cell |
| Skill vs baseline | `1 - MAE(model) / MAE(seasonal_naive)` on the points both forecast; "beats baseline" = skill > 0 |
| Pinball loss | mean over tau in {0.1, 0.5, 0.9} of `mean(max(tau d, (tau - 1) d))`, `d = y - q_tau` |
| Coverage | share of actuals with `p10 <= y <= p90` (target 0.80) |
| Mean rank | rank of the model on each cell's MASE, averaged over cells |
| Runtime | total fit time and predict time per variant |

Because MASE is scaled by the baseline's own in-sample error, the seasonal-naive baseline scores close to 1 out of
sample (0.988 on the quick demo). The `best_model` of an experiment, used as the default in forecast mode, is the one
with the lowest mean rank.

### 7.3 Significance, ranks and win rates

- **Diebold-Mariano** (`evaluation/significance.py`), with the Harvey-Leybourne-Newbold small-sample correction:
  the loss series is the cross-cell mean absolute error per (origin, ds); `d = |e_model| - |e_base|`; long-run variance
  with autocovariances up to lag h - 1; `DM = mean(d) / sqrt(var / n)`, multiplied by
  `sqrt((n + 1 - 2h + h(h - 1)/n) / n)`; two-sided p-value from a t distribution with n - 1 degrees of freedom.
  A negative statistic means the model has lower loss than the baseline. The leaderboard shows `dm_stat` and
  `dm_pvalue` against the baseline; the win-rate matrix shows pairwise p-values.
- **Ranks**: each model is ranked on every (origin, cell) unit by its pooled scaled error (tied models share the best rank);
  the tab shows the count per rank and the share of first places.
- **Win rate**: `matrix[i][j]` = share of (origin, cell) units where model i has a lower error than model j (ties
  count 0.5).

### 7.4 Segments

Each point is labelled (`evaluation/segments.py`) by area type, period (normal / ramadan / summer / school_break),
special day (none / holiday / eid), event (local event or not), peak (19:00-23:00, i.e. hours 19-22) vs off-peak,
horizon bucket (1-6 h, 7-12 h, 13-24 h, plus longer buckets for longer horizons) and anomaly window (from the ground
truth). Leaderboard, metrics and diagnostics accept any `<dimension>:<value>` segment.

### 7.5 Leakage protections

- `Panel.history(origin)` returns only rows with `ds < origin`; `Panel.future_exog(origin, h)` returns rows for the
  horizon **without the target**: calendar from the dates, planned events, weather as a simulated forecast, and
  past-only columns only as lags k >= h.
- A past-only lag shorter than the horizon is rejected with an error ("that would leak").
- `check_no_overlap` asserts that every fold's training data ends strictly before its evaluation targets.
- Models never receive the evaluation targets; the engine computes metrics from `actuals(origin, h)`.
- `app/backend/tests/test_leakage.py` proves it: history and future inputs ignore any change to the future, history
  is strictly before the origin, short past-only lags are rejected, lag columns in the future come from before the
  origin, and the engine never passes targets to `predict`.

---

## 8. Results so far

Read these numbers with the caveats in 8.5: the data is synthetic and the quick demo is small.

### 8.1 Quick demo leaderboard (CLI, 10 cells, hourly, 24 h horizon, 7 daily origins 2026-09-24..30, one fit, fast presets)

Total run time 378 s. All 18 variants finished and all beat the seasonal-naive baseline
(`storage/cli_runs/quick_demo/report.html`).

| model | MASE | WAPE | P10-P90 coverage | skill vs baseline |
|---|---|---|---|---|
| xgboost+cov | 0.713 | 0.256 | 76.4% | 28.5% |
| lightgbm+cov | 0.714 | 0.256 | 77.0% | 28.3% |
| chronos_bolt (zero-shot) | 0.720 | 0.260 | 80.2% | 27.4% |
| lightgbm | 0.729 | 0.261 | 77.2% | 27.0% |
| nbeatsx+cov | 0.730 | 0.261 | 81.0% | 27.0% |
| xgboost | 0.731 | 0.261 | 77.2% | 26.9% |
| nbeatsx | 0.741 | 0.267 | 79.8% | 25.4% |
| gru+cov | 0.754 | 0.270 | 77.4% | 24.5% |
| lstm+cov | 0.757 | 0.271 | 80.5% | 24.4% |
| patchtst | 0.804 | 0.284 | 82.6% | 20.5% |
| prophet+cov | 0.808 | 0.281 | 80.1% | 21.4% |
| prophet | 0.818 | 0.285 | 80.5% | 20.4% |
| lstm | 0.826 | 0.293 | 78.5% | 18.2% |
| gru | 0.841 | 0.293 | 77.5% | 18.0% |
| auto_ets | 0.895 | 0.299 | 81.8% | 16.5% |
| auto_arima+cov | 0.915 | 0.324 | 81.8% | 9.4% |
| auto_arima | 0.964 | 0.336 | 81.9% | 6.2% |
| seasonal_naive (baseline) | 0.988 | 0.358 | 81.2% | 0 |

Standard benchmark (100 cells, 28 origins, weekly refit), from the per-family runs: xgboost+cov 0.699,
lightgbm+cov 0.700, xgboost 0.718, lightgbm 0.719 (ML, 17.5 min); gru+cov 0.716, nbeatsx+cov 0.718, lstm+cov 0.721,
nbeatsx 0.730, chronos_bolt 0.733, gru 0.773, lstm 0.774, patchtst 0.775 (deep + foundation, 28 min); baseline 1.002.
The run with every model in one experiment has not finished yet (`storage/standard_run.log`).

Covariates help every covariate-capable model. In the API experiment `e_5fd3408b` (quick demo settings, 9 variants)
the MASE gain from covariates was 1.2% for Prophet, 2.0% for LightGBM, 4.3% for GRU and 5.0% for AutoARIMA. There the
lead of lightgbm+cov (MASE 0.714) over the baseline (0.988) has a Diebold-Mariano p-value of about 1e-17.

### 8.2 Explainability findings (experiment `e_5fd3408b`, post-hoc, 1,680 predicted rows)

Share of mean |SHAP| by feature group:

| group | lightgbm (10 features) | lightgbm+cov (24 features) |
|---|---|---|
| Rolling means (same-hour mean of the last 7 days, 1-day mean) | 52.0% | 34.4% |
| Target lags | 29.6% | 22.8% |
| Calendar (hour, weekday, weekend) | 18.4% | 27.0% |
| Past-only covariates (`active_devices_lag24`, `avg_rsrp_dbm_lag24`) | - | 5.9% |
| Static cell features | - | 4.8% |
| Holidays, periods, events | - | 2.8% |
| Weather | - | 2.3% |

The single most important feature in both variants is the same-hour rolling mean of the last 7 days (50% of mean
|SHAP| univariate, 33% with covariates), followed by `lag1` and `hour`. With covariates, part of what the lags carried
moves to the calendar and to `active_devices_lag24`. Weather and special days matter little, which is consistent with
the small effects the generator injects (+5% for rain or heat) and with the September evaluation window, which has no
Ramadan or Eid.

### 8.2b Ensembles (experiment `e_5fd3408b`, 7 origins)

| model | MASE | P10-P90 coverage |
|---|---|---|
| lightgbm+cov (best single) | 0.7142 | 77.0% |
| ens_mean_top3 | 0.7155 | 76.7% |
| ens_median_top3 | 0.7157 | 77.9% |
| ens_all_median | 0.7349 | 82.4% |
| ens_stacked | 0.7413 | 81.2% |

No ensemble beats the best single model on this short run. `ens_mean_top3` against lightgbm+cov is a statistical tie:
the Diebold-Mariano p-value is 0.66, and the ensemble wins 48.6% of (origin, cell) pairs.

The first origin uses equal weights over all 8 models and costs the top-3 ensembles their edge. On origins 2-7 alone,
`ens_mean_top3` is 0.25% better on MASE, which is noise-level. The ensembles do have better-calibrated bands
(81-82% coverage against 77%). The 28-origin standard run would give a fairer verdict.

### 8.3 Capacity planning findings (built-in dataset, threshold 80%, horizon 24 months)

- Network p95 busy-hour load is 33%; the highest current busy-hour p95 load is 44% (cell `200026_2`, urban, band 42,
  110 Mbps). Median growth is 0.93% per month, close to the +1% per month the generator injects.
- No cell reaches 80% within 24 months at weight 1. On its trend alone, the worst cell would get there in about
  61 months; the median trend-only crossing is about 243 months.
- Seasonal effects estimated per area type (removed before the trend fit): Ramadan +39% urban and suburban, +20% rural,
  +11% campus; summer +10% urban, -58% campus; school break -50% campus; holidays/Eid +10% urban, -21% campus. The
  campus summer and school-break effects match the generator's -60% and -50%.
- What-if with the subscriber weight (12-month horizon): weight 2 puts 12 cells above 80% within the horizon (9 solved
  by steering traffic to co-sited cells, 3 by adding a carrier); weight 3 gives 17 (13 carriers, 3 steering, 1 small
  cell); weight 20 puts 96 cells over the threshold now (62 small cells, 35 carriers).

### 8.4 Anomaly detection findings (built-in dataset, hourly grid)

Thresholds chosen by the best F1 on the first half (2025-11-29..2026-05-16, 24 injected anomalies); numbers below are
on the second half (2026-05-16..2026-10-31, 11 anomalies):

| detector | threshold | alerts | true | false | explained | precision | recall | F1 | alerts/day |
|---|---|---|---|---|---|---|---|---|---|
| STL-like residual (best on the first half) | 4.73 | 4 | 1 | 2 | 1 | 0.33 | 0.09 | 0.14 | 0.02 |
| Robust seasonal z-score | 5.00 | 34 | 0 | 30 | 4 | 0.00 | 0.00 | 0.00 | 0.20 |
| Seasonal-naive ratio | 3.12 | 1,991 | 2 | 1,484 | 505 | 0.001 | 0.18 | 0.003 | 11.8 |
| Isolation Forest | 0.68 | 1,232 | 0 | 1,023 | 209 | 0.00 | 0.00 | 0.00 | 7.3 |
| Volume-per-device z-score | 5.00 | 25 | 0 | 22 | 3 | 0.00 | 0.00 | 0.00 | 0.15 |
| Combined (max of per-device z and seasonal z) | 5.00 | 53 | 0 | 46 | 7 | 0.00 | 0.00 | 0.00 | 0.31 |

On the first half the per-device detector found 2 of 24 anomalies with 40 alerts (F1 0.067), better than the seasonal
z-score (1 of 24, F1 0.045) but behind the STL-like residual (F1 0.089); on the second half neither per-device detector finds any
of the 11 test anomalies. These numbers were read from the running API on 2026-11-28, after the
per-device detector was added; re-check them on the Anomaly page if the detectors change.

Outages: reading NaN slots finds 108 of 110 injected outages with no false alarm (trivial, since outages are gaps in
cell_view); a level-drop detector on the observed hours finds 10 of 110 with 24,198 alerts.

What this means: injected spikes of x2-3 for 1-2 hours on one cell are hard to separate from ordinary hourly noise,
and there are only 11 of them in the test half, so one hit more or less moves recall by 9 points. Low precision is a
real result, not a bug. The per-device detectors use `active_devices`, which the generator leaves unchanged during an
injected anomaly, so they exploit how this dataset was built rather than give independent evidence.

### 8.5 Caveats

- The data is synthetic: the ranking says which model family captures **this generator's** structure (strong daily and
  weekly seasonality, small multiplicative effects, Poisson session noise). It does not prove the same order on real
  Orange traffic.
- The quick demo has 10 cells and 7 origins in one September week. Differences of 0.01-0.02 MASE between the top
  models are within the spread you would see with other weeks; use the standard run and the Diebold-Mariano p-values
  (between the top models, not only against the baseline) before concluding.
- Diebold-Mariano p-values against the baseline are tiny partly because there are many points; they test equal
  accuracy, not a practically large difference.
- Every origin is at 00:00, so "error by lead time" is also "error by hour of day".
- Deep models on the GPU are seeded but not bit-for-bit deterministic.
- At weight 1 no cell reaches the alert threshold, so the alerting and capacity features are only exercised through
  the threshold slider and the what-if weight.

---

## 9. Forecast mode and capacity alerts

`forecasting/forecast.py`, `forecasting/alerts.py`, `data/weather.py`.

1. The chosen model (default: the best mean-rank model of the latest finished experiment on the dataset) is trained on
   all data up to the cut-off (default: end of the data), with the same training-window limits as in backtests.
2. Future covariates: calendar from `config/calendar.yaml`; planned events from `data/ground_truth/events.csv` plus any
   entered by the user; weather:
   - if the forecast window is inside the Open-Meteo forecast range (about 92 days back to 15 days ahead of today),
     the live forecast API at each ~5 km grid point (`https://api.open-meteo.com/v1/forecast`), cached in
     `storage/cache/weather/`;
   - otherwise archive values plus forecast-like noise, labelled "simulated weather forecast";
   - if both fail, seasonal averages (month x hour) from the history.
3. Load per step: `load = traffic x 8 / (capacity_mbps x seconds per step)`, for P10, P50 and P90.
4. An alert is raised for a cell when its **P90 load** exceeds the threshold (default 0.8) at any step. The alert row
   gives the first crossing, the number of steps over, the peak time, the peak P50 and P90 load, and the maximum
   probability of exceeding.
5. Probability of exceeding the threshold, from a **split-normal** fitted to the three quantiles: median P50, lower
   scale `s_lo = (P50 - P10) / 1.2816`, upper scale `s_hi = (P90 - P50) / 1.2816` (1.2816 = z of the 90% quantile),
   which reproduces the three quantiles exactly:

   ```
   P(load > thr) = 1 - Phi((thr - P50) / s_hi)   if thr >= P50
                 = 1 - Phi((thr - P50) / s_lo)   if thr <  P50
   ```

Outputs go to `storage/forecasts/<id>/` (`forecast.parquet`, `alerts.csv`, config); the export endpoint returns a
CSV zip or an HTML report.

---

## 10. Capacity planning and anomaly detection: methods

### 10.1 Capacity planning (`forecasting/capacity.py`)

Transparent, no model training:

1. **Busy-hour load.** Hourly load = `traffic_mb x 8 / (capacity_mbps x 3600)`. For each cell c and ISO week w,
   `W[c, w]` = 95th percentile of the cell's hourly loads in that week. Weeks with less than 70% of their hours
   observed are dropped.
2. **Seasonality removal.** `y[c, w] = ln W[c, w]`. Within each area type, a pooled within-cell least-squares
   regression `y[c,w] - mean_c(y) = b (t[w] - mean t) + sum_k g_k (x[w,k] - mean x_k) + e`, where t is in months and
   `x[w, k]` is the share of hours of week w in Ramadan, summer, school break, or on a holiday/Eid day. The common trend
   b only keeps the period effects `g_k` from absorbing growth. Adjusted series: `a[c, w] = y[c, w] - sum_k g_k x[w, k]`.
3. **Robust trend per cell.** Theil-Sen on `(t, a[c, .])` gives slope s (ln load per month), intercept i and the 80%
   confidence interval `[s_lo, s_hi]`; residual quantiles r10, r90 give the level uncertainty.
4. **Projection**, week by week (dt = months after the last full week T):

   ```
   ln L50(dt) = i + s T + s dt + seas(dt) + ln F + ln(1 + G) dt / 12
   ln L90(dt) = ln L50 + (s_hi - s) dt + r90
   ln L10(dt) = ln L50 + (s_lo - s) dt + r10
   ```

   `seas(dt)` re-applies the period effects of the same ISO week one year earlier; F is the scenario demand multiplier
   (subscriber weight x weather uplift x event uplift on the event cells; 1 in the base case) and G the extra yearly
   subscriber growth.
5. **Months to exhaustion** = first projected week with `L50 >= threshold` (0 if the current p95 busy-hour load is
   already above it). Earliest / latest = first week with L90 / L10 above the threshold. `months_trend` is the
   closed-form trend-only crossing `(ln thr - ln level - ln F) / (s + ln(1 + G) / 12)`, also beyond the horizon.
6. **Recommended action per cell**, cheapest first, from the projected peak over the planning horizon against the
   scenario capacity:
   - **ok**: peak below the threshold;
   - **steering**: peak at most 1.25 x the threshold and co-sited cells (same `site_id`) have enough spare capacity
     below the threshold to absorb the excess;
   - **carrier**: the smallest 10 or 20 MHz carrier of the same duplex type that brings the peak under the threshold
     (FDD +7.5 Mbps/MHz, band 42 +5.5 Mbps/MHz);
   - **small cell**: N band-42 small cells of 20 MHz (+110 Mbps each) for urban, suburban and campus cells; rural cells
     get N 20 MHz low-band carriers instead.

Loads are demand loads: a value above 100% means demand exceeds capacity. Known simplification: religious dates move
about 11 days earlier each year, and the projection ignores that (it reuses last year's ISO weeks).

### 10.2 Anomaly detection (`evaluation/anomaly.py`)

All detectors work on `L = log1p(traffic_mb)` as a cells x hours matrix and return an upward score (higher = more
anomalous). Residuals are divided by a robust per-(cell, hour-of-day) MAD, so scores are comparable robust z values.

| detector | expected value / score |
|---|---|
| `seasonal_z` | median of the same hour-of-week over the previous 6 weeks in the same calendar regime (same period, not a holiday/Eid), at least 2 of them; causal (blind for about 2 weeks after a regime change) |
| `stl_like` | centred 7-day rolling-median trend + median hour-of-week profile per period (non-causal) |
| `naive_ratio` | same hour one week earlier (the seasonal-naive forecast) |
| `iforest` | Isolation Forest on the three residuals + hour and weekday (unsupervised, symmetric: also flags drops; the score is not a z value) |
| `per_device_z` | `r = log((traffic + 1 MB) / (active_devices + 1))` at 15-minute resolution, expected = median of the same slot-of-week over up to 6 previous weeks in the same regime, robust z per (cell, hour of day), averaged over a trailing 1-hour window, max per hour |
| `combined` | the larger of `per_device_z` and `seasonal_z` |

Scoring:

- No score in the first 4 weeks (warm-up). The rest is split in two halves. The threshold of each detector is the one
  with the best F1 on the **first half** (40-step threshold grid; ties go to the higher threshold); the headline
  numbers are on the **second half**. Ground truth is never used to fit a detector.
- An alert run is a set of consecutive flagged hours (one-hour gaps closed). A run that overlaps an injected anomaly
  window is a true positive. A run on a known event (+/-1 h), on a holiday/Eid day (or the same hour a week later), or
  within 7 days after a period change is **explained** and left out of precision; `precision_strict` counts it as false.
- `precision = TP / (TP + FP)`, `recall` = share of injected anomalies with at least one alert hour inside their
  window, `F1 = 2PR / (P + R)`, alerts per day, mean delay to the first alert hour.
- Outages are scored separately: `missing_data` reads NaN slots, `level_drop` flags observed hours with seasonal z < -2.

The first computation for all 100 cells takes about 15-25 s; the API warms it in a background thread at startup and
caches it.

---

## 11. API reference (summary)

Base URL `http://127.0.0.1:8000/api`. Interactive docs and schemas: <http://127.0.0.1:8000/docs>. Detailed request
and response shapes for the M6 endpoints: [`app/backend/API.md`](app/backend/API.md). Errors are
`{"detail": "<message>"}` with 400, 403, 404, 409, 413 or 422; NaN is returned as `null`.

| group | endpoints |
|---|---|
| System | `GET /health`, `GET /models`, `GET /calendar`, `GET /system?check_apis=true` |
| Datasets | `GET /datasets`, `POST /datasets/upload`, `GET /datasets/{id}`, `POST /datasets/{id}/accept`, `DELETE /datasets/{id}`, `GET /datasets/{id}/validation` |
| Dataset data | `GET /datasets/{id}/cells`, `/series`, `/profiles?by=period\|weekday`, `/devices/summary`, `/events` |
| Data-page visuals | `GET /datasets/{id}/viz/heatmap`, `/viz/calendar`, `/viz/cells`, `/viz/load`, `/viz/periods`, `/viz/weather`, `/viz/mix`, `/viz/quality` (scope with `cell_id` or `area_type` where relevant) |
| Home KPIs | `GET /datasets/{id}/kpis` |
| Capacity planning | `GET /datasets/{id}/capacity?threshold&horizon_months`, `GET /datasets/{id}/capacity/cells/{cell_id}?threshold&horizon_months&factor&extra_growth_pct_year`, `POST /datasets/{id}/capacity/scenario` |
| Anomaly lab | `GET /datasets/{id}/anomalies/summary`, `GET /datasets/{id}/anomalies/detections?detector&threshold&label&limit`, `GET /datasets/{id}/anomalies/series?cell_id&detector&threshold&start&end` |
| Experiments | `POST /estimate`, `POST /experiments`, `GET /experiments`, `GET /experiments/{id}`, `DELETE /experiments/{id}`, `POST /experiments/{id}/cancel`, `GET /experiments/{id}/progress[?stream=1]` (SSE) |
| Results | `GET /experiments/{id}/leaderboard?metric&segment`, `/metrics?by=model\|cell\|segment\|horizon`, `/diagnostics?segment`, `/origins`, `/forecasts?cell_id&model&origin&history_days`, `/export?format=csv\|html&part=bundle\|forecasts` |
| Explainability | `GET /experiments/{id}/explain?top&features`, `POST /experiments/{id}/explain?models` (post-hoc) |
| Forecast mode | `POST /forecasts`, `GET /forecasts`, `GET /forecasts/{id}`, `POST /forecasts/{id}/cancel`, `DELETE /forecasts/{id}`, `GET /forecasts/{id}/forecast?cell_id`, `GET /forecasts/{id}/alerts`, `GET /forecasts/{id}/export?format=csv\|html` |

---

## 12. Configuration, storage, caching and performance

### 12.1 Settings

`app/backend/forecast_platform/core/config.py`. Override with environment variables:

| variable | default | meaning |
|---|---|---|
| `FP_PROJECT_ROOT` | four levels above `config.py` | project root (where `data/` and `config/` live) |
| `FP_STORAGE_DIR` | `<root>/storage` | runtime state |
| `FP_UPLOAD_LIMIT_MB` | 500 | upload size limit |
| `FP_N_JOBS` | CPU count - 1 | joblib workers per job |
| `FP_SEED` | 42 | default seed |
| `FP_WORKER_POLL_SEC` | 2.0 | worker polling interval |

Benchmark presets: `app/backend/configs/*.yaml` (any `ExperimentConfig` field). Calendar: `config/calendar.yaml`.
Generator parameters: `PARAMS` in `generate.py`, copied to `config/run_<preset>.json` at every run.

### 12.2 Storage layout (`storage/`, git-ignored)

```
storage/
  app.db                       SQLite (WAL) shared by the API and the worker: Dataset, Experiment, Forecast tables
  datasets/<id>/               uploaded datasets as Parquet, devices_summary.json cache
  experiments/<id>/            config.json, forecasts.parquet, leaderboard.csv, summary.json, logs.txt, explain/, report.html
  forecasts/<id>/              forecast.parquet, alerts.csv, config
  cache/model_timings.json     per-model timings used by the run-time estimate
  cache/weather/               Open-Meteo forecast responses
  cache/lightning/             PyTorch Lightning root dir (logs and checkpoints disabled)
  cli_runs/<name>/             CLI benchmark outputs (quick_demo, standard, per-milestone runs)
  api.log, worker.log, vite.log, standard_run.log
```

### 12.3 Caching

- API results (KPIs, diagnostics, explanations, viz aggregations, capacity fits, anomaly scores) are kept in small
  in-memory LRU caches keyed on the source file's modification time, so they refresh when the data or results change.
- The device summary is cached on disk (`?refresh=true` recomputes); the anomaly context is warmed at startup.
- Every Open-Meteo response is cached on disk (`data/weather/` for the archive, `storage/cache/weather/` for
  forecasts); the Settings reachability check is cached for 2 minutes.

### 12.4 Performance (this machine: AMD Ryzen 5 3600, 6 cores / 12 threads, 17 GB RAM, RTX 2060 Super)

| task | time |
|---|---|
| Dataset generation, full preset | 87 s (+ 124 s validation) |
| Quick demo benchmark, 18 variants | 378 s |
| Standard benchmark, ML family | 17.5 min |
| Standard benchmark, deep + foundation | 28 min |
| Post-hoc explanations, quick demo | a few seconds per tree variant |
| Anomaly scores, 100 cells, first call | about 15-25 s, then cached |
| Device summary, first call | about 10 s, then cached |
| Settings page, first load | about 10 s (torch import and Open-Meteo check), then cached |

---

## 13. Testing and quality

- **Backend**: 106 pytest tests in `app/backend/tests` (collected on 2026-11-28): metrics on hand-computed examples
  (zeros, NaN), splits, leakage (`test_leakage.py`), resampling, calendar parsing, upload validation, the baseline
  against statsforecast, the model contract on a tiny synthetic dataset (3 series, 3 weeks: standard output format
  and `p10 <= p50 <= p90`), ML and deep adapters (including "trimmed predict equals full-history predict"), the engine,
  forecast mode, API endpoints (FastAPI TestClient), KPIs, Data-page aggregations, diagnostics, explanations,
  capacity planning and the anomaly lab.
- **Frontend**: `npm run build` (TypeScript type-check `tsc -b`, then Vite build) and `npm run lint` (oxlint).
- **Lint backend**: `../.venv/Scripts/python.exe -m ruff check forecast_platform tests` from `app/backend`.
- **Sanity check**: the seasonal-naive baseline has skill 0 by definition and at least one model must beat it; on
  the quick demo every model does.

Run everything with `scripts/test.ps1` (or `make test`).

---

## 14. Limitations, known issues and open decisions

Open decisions:

- **Subscriber `weight` column.** Without it each simulated device is one subscriber, so P90 cell loads peak around
  10-40%, forecast mode raises no alerts at the default 80% threshold, and capacity planning finds no cell at risk. The
  Capacity page's weight slider shows what a weight would do, but it is not a dataset column.
- **5-minute buckets** instead of 15 minutes (about 3x more rows).
- **Real cells**: replace the synthetic fallback with an OpenCelliD extract (MCC 605, MNC 01, LTE), a CellMapper account
  export, or values typed by hand into `data/input/cells.csv`; same for `data/input/nperf_zones.csv`. Any automated
  fetcher needs a terms-of-use check and approval first.
- **Calendar dates** marked "verify" in `config/calendar.yaml` (Eid, Ramadan, Islamic New Year, Mawlid, school
  breaks) still need checking.

Known issues and limitations:

- The standard benchmark with every model in one run has not finished; standard numbers above come from per-family runs.
- Capacity projection reuses last year's ISO weeks for Ramadan, Eid and other religious periods, which move about
  11 days earlier each year.
- Cancelling an experiment takes effect between folds, so a long first fit finishes before it stops.
- GPU runs are seeded but not bit-for-bit deterministic.
- AutoARIMA and AutoETS use a daily season only (weekly is too slow or unsupported); Prophet cannot use the newest
  observations between refits.
- Only the tree models have per-feature explanations.
- Anomaly scores are evaluated on 11 test anomalies only; the per-device detectors rely on a property of the generator.
- First loads: Settings about 10 s, anomaly lab 15-25 s, device view about 10 s (all cached afterwards).
- `app/backend/API.md` describes the API as of milestone M6; endpoints added later (KPIs, viz, diagnostics, explain,
  capacity, anomalies, forecast HTML export) are listed in section 11 and in `/docs`.
- Out of scope for v1: user accounts and roles, cloud deployment, live connection to Orange systems. The data layer is
  modular, so a real Orange source can be added later as another loader.

---

## 15. Glossary

| term | meaning |
|---|---|
| Cell | one sector of a base station on one band; identified as `<site_id>_<local cell>` |
| Site (eNB) | a base-station location; its cells share coordinates |
| Band | LTE frequency band: 1, 3, 20 (FDD) or 42 (TDD, used here for fixed-wireless routers) |
| FDD / TDD | frequency- / time-division duplex; sets the Mbps per MHz used in the capacity rule |
| RSRP | reference signal received power, in dBm (closer to 0 is stronger; below -105 dBm counted as poor) |
| Load (`load_pct`) | traffic in a slot against what the cell can carry in that slot: `MB x 8 / (capacity_mbps x seconds)` |
| Busy-hour load | load at the hourly level; capacity planning uses its weekly 95th percentile |
| Origin | the moment a forecast is made; the model sees only data before it |
| Horizon | number of steps forecast from an origin (24 hourly steps by default) |
| Fold / refit | one origin of the backtest / re-training the model (weekly by default) |
| Local vs global model | one model per cell vs one model trained on all cells |
| Covariate (exogenous variable) | an input other than the target's own past: calendar, weather, lags of other columns, cell features |
| Known-future / past-only | covariates known for the horizon (calendar, planned events) vs only known up to the origin (used as lags >= horizon) |
| Leakage | using information from after the origin; the engine and tests prevent it |
| Seasonal naive | forecast = the value one week earlier at the same hour; the baseline |
| MASE | mean absolute error divided by the in-sample error of the seasonal naive; < 1 beats it |
| WAPE, sMAPE, RMSE, MAE | error measures (section 7.2) |
| Skill | `1 - MAE(model) / MAE(baseline)`: the share of the baseline's error removed |
| P10 / P50 / P90 | 10%, 50% (median, the point forecast) and 90% quantiles; P10-P90 is an 80% interval |
| Coverage | share of actuals inside P10-P90; 80% means well calibrated |
| Pinball loss | the loss minimised by a correct quantile forecast; lower is better |
| Conformal interval | interval built from the model's own past errors on held-out windows |
| Diebold-Mariano test | test of whether two forecasts have equal expected loss |
| Pareto front | models for which no other model is both faster and at least as accurate |
| SHAP / TreeSHAP | per-row attribution of a forecast to each feature (exact and fast for tree models) |
| Gain importance | total loss reduction from the splits on a feature |
| Theil-Sen | robust slope estimate: the median of the slopes between all pairs of points |
| Split-normal | a normal distribution with different spreads below and above the median |
| Precision / recall / F1 | share of alerts that are real / share of real anomalies found / their harmonic mean |
| Ground truth | the outages, anomalies and events the generator injected, logged in `data/ground_truth/` |
| Ramadan, iftar, sahur | the fasting month; the evening meal (about 18:30) and the pre-dawn meal (about 03:00-04:00) |
| Eid | Eid al-Fitr (end of Ramadan) and Eid al-Adha |
| cell_view | the per-cell, per-15-minute aggregate the models read |
