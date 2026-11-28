# Backend API (M6)

Base URL `http://localhost:8000/api`. Interactive docs: `http://localhost:8000/docs` (OpenAPI at `/openapi.json`).
All responses are JSON unless stated. Errors are `{"detail": "<message>"}` with 400 (bad input), 403, 404, 409 (state
conflict), 413 (upload too large), 422 (schema validation; `detail` is a readable string plus an `errors` list).
NaN is returned as `null`. Timestamps are local Tunisia time, naive ISO strings (`2026-09-24T00:00:00`).

## Run

```
cd app/backend
../.venv/Scripts/python.exe -m uvicorn forecast_platform.api.app:app --port 8000     # API
../.venv/Scripts/python.exe -m forecast_platform.worker                              # job worker (separate process)
../.venv/Scripts/python.exe -m forecast_platform.worker --once                       # run queued jobs, then exit
```

The API and the worker share `storage/app.db` (SQLite, WAL). Experiments are queued by the API and run by the worker,
one at a time. Output of experiment `<id>` goes to `storage/experiments/<id>/` (forecasts.parquet, leaderboard.csv,
summary.json, config.json, logs.txt). Env vars `FP_STORAGE_DIR`, `FP_UPLOAD_LIMIT_MB`, `FP_WORKER_POLL_SEC`, `FP_N_JOBS`.
If `data/cell_view_all.parquet` is missing, the API still starts; `/health` reports
`builtin_dataset.available=false` with the message "run the dataset generator first: python generate.py --preset full"
and `/datasets` carries it in the `X-Builtin-Dataset-Error` header.

## System

| endpoint | response |
|---|---|
| `GET /health` | `{"status":"ok","builtin_dataset":{"available":true,"message":null},"storage_dir":"..."}` |
| `GET /models` | registry list: `[{"name":"auto_arima","label":"AutoARIMA (daily season)","family":"statistical","supports_exog":true,"supports_quantiles":true,"is_global":false,"quantile_source":"80% prediction interval","library":"statsforecast","presets":{"fast":{...},"standard":{...}},"param_schema":{...},"optional":false,"available":true,"unavailable_reason":null}]` (families: baseline, statistical, machine_learning, deep_learning, foundation) |
| `GET /calendar` | `{"weekend":["Saturday","Sunday"],"special_days":[{"date":"2026-01-01","kind":"holiday"}],"periods":[{"period":"ramadan","start":"2026-02-18","end":"2026-03-19"}]}` |
| `GET /system?check_apis=true` | `{"versions":{"python":"3.11.15","pandas":"3.1.1","statsforecast":"2.0.2",...},"cpu":{"name":"...","logical_cores":16,"physical_cores":8,"n_jobs":15},"ram":{"total_gb":31.9,"available_gb":12.0},"gpu":{"cuda":true,"device":"NVIDIA ...","torch":"2.14.1+cu126"},"weather_api":{"forecast":"reachable","archive":"reachable","cache_files":3,"cache_mb":0.1,...},"storage":{"dir":"...","size_mb":120.4},"builtin_dataset_error":null}` (weather check takes up to ~5 s, cached 2 min; `check_apis=false` skips it) |

## Datasets

`DatasetOut` = `{"id":"builtin","name":"Generated Greater Tunis dataset","kind":"builtin|upload","status":"ready|pending|invalid","n_series":100,"n_rows":3504000,"start":"2025-11-01 00:00:00","end":"2026-10-31 23:45:00","base_freq":"15min","created":"...","default_target":"traffic_mb","numeric_columns":[...],"categorical_columns":[...],"has_raw":true,"has_ground_truth":true,"has_cells":true}`.
Note: for the built-in dataset `numeric_columns` currently also lists the categorical columns (special_day, period,
local_event) because of how the loader classifies Parquet dictionary types.

| endpoint | notes |
|---|---|
| `GET /datasets` | `DatasetOut[]` |
| `GET /datasets/{id}` | `DatasetOut` (404 if unknown) |
| `POST /datasets/upload` | multipart: `file` (csv/parquet), optional `cells_file`, optional `name`. Returns `{"dataset": DatasetOut, "validation": {...}}`. Status is `pending` (valid, needs accept) or `invalid` (validation.errors lists why). Unreadable files give 400. |
| `GET /datasets/{id}/validation` | `{"format":"series|raw","ok":true,"errors":[],"notes":[],"columns":[{"name","dtype"}],"inferred_freq":"h","start","end","n_series","n_rows","duplicates","gaps","gap_share","nan_share":{},"negative_values":{},"covariates":{"known_future":[],"forecastable":[],"past_only":[],"static":[]},"target_candidates":[],"default_target":"traffic_mb"}` |
| `POST /datasets/{id}/accept` | pending -> ready; returns `DatasetOut` (409 if not pending) |
| `DELETE /datasets/{id}` | `{"deleted":id}`; 403 for builtin; 409 if an experiment is queued/running on it |

Dataset data endpoints require status `ready` (409 otherwise).

### `GET /datasets/{id}/cells`
```json
{"dataset_id":"builtin","target":"traffic_mb","freq":"h",
 "units":{"mean_traffic":"mean traffic_mb per hourly slot","load_pct":"fraction (1.0 = 100% of capacity)"},
 "cells":[{"cell_id":"200001_1","site_id":200001,"band":"3","bandwidth_mhz":20,"capacity_mbps":150,"lat":36.84,"lon":10.19,
           "area_type":"urban","zone_coverage":"4G+","zone_dl_mbps":41.7,"mean_traffic":2291.4,"mean_load_pct":0.09,"max_load_pct":0.31}]}
```

### `GET /datasets/{id}/series?cell_id=A&cell_id=B&start&end&freq&columns&max_points=5000`
`cell_id` repeatable or comma separated (1-50), `columns` comma separated (default target; categorical columns such as
`period,special_day,local_event` allowed, used for overlays), `freq` in `15min|h|D` (not finer than the base).
```json
{"dataset_id":"builtin","cell_ids":["200001_1"],"missing_cells":[],"columns":["traffic_mb","period"],
 "base_freq":"15min","freq":"3h",
 "downsample":{"applied":true,"points_before":8760,"note":"downsampled from 8760 points per series to at most 5000: re-aggregated to 3h (sum for traffic/volume columns, mean for the others)"},
 "aggregation_note":null,
 "series":{"200001_1":{"timestamp":["2026-09-01T00:00:00"],"traffic_mb":[123.4],"period":["normal"]}}}
```
If a series has more than `max_points` points it is re-aggregated to a coarser step (1h, 3h, 6h, 12h, 1D, 7D);
`freq` in the response is the step actually returned. Unknown cells -> 404 if none match, otherwise listed in `missing_cells`.

### `GET /datasets/{id}/profiles?by=period|weekday&cell_id&target&period`
`cell_id` optional (comma list; default all cells = mean per cell-hour). 
- `by=period`: `{"by":"period","cells":"all","target":"traffic_mb","unit":"...","profiles":{"normal":{"hour":[0..23],"mean":[24 values],"n_slots":[24 ints]},"ramadan":{...},"summer":{...},"school_break":{...}}}`
- `by=weekday` (heatmap, optional `period` filter): `{"by":"weekday","weekdays":["Monday",...],"hours":[0..23],"matrix":[[24 values] x 7],"period":null,...}`

### `GET /datasets/{id}/devices/summary` (built-in / datasets with raw data; else 404)
Computed from two sampled months of the raw table (2026-03 and 2026-09), cached in `storage/datasets/<id>/devices_summary.json` (`?refresh=true` recomputes; first call about 10 s).
```json
{"sample_files":["dataset_2026-03.parquet","dataset_2026-09.parquet"],"n_rows":7046378,"note":"...",
 "usage_mb_per_device_day":{
   "by_device_type":{"router":{"n_device_days":30450,"mean_mb":6507.4,"percentiles_mb":{"p10":..,"p25":..,"p50":..,"p75":..,"p90":..,"p99":..},
                     "histogram":{"edges_mb":[41 log-spaced edges 1e-3..1e5],"counts":[40 ints]}}},
   "by_service_type":{"video":{...same shape...}}},
 "mb_per_active_minute":{"by_device_type":{"smartphone":12.13,"router":40.88},"by_service_type":{"video":20.35},
                         "by_device_and_service":{"smartphone|video":20.35}}}
```

### `GET /datasets/{id}/events?cell_id&start&end`
`{"dataset_id","available":true,"events":[{"cell_id","start","end","kind":"match","uplift":0.41,"venue":true}],"outages":[{"cell_id","start","end"}],"anomalies":[{"cell_id","start","end","factor"}]}` (empty lists when the dataset has no ground truth).

## Experiments

Body of `POST /experiments` and `POST /estimate`: any subset of the engine's `ExperimentConfig` (omitted fields take
engine defaults; unknown fields -> 422):
`name, dataset_id (default "builtin"), target, cells[], area_types[], n_cells, freq (15min|h|D), horizon, train_start, eval_start, eval_end, validation_start, validation_end, step, refit_every, models[], preset (fast|standard), model_params{}, covariates{use,study,spec}, missing (none|linear|seasonal), train_windows_weeks{}, foundation_context, final_evaluation, baseline, seed, n_jobs`.
The baseline model is always run in addition to the selected models. Validation (400): unknown dataset/model/target,
bad freq, evaluation window outside the data or reaching the locked October test without `final_evaluation`,
unknown cells, window too short, past-only covariate lags that would leak.

`ExperimentOut`:
```json
{"id":"e_5cba4a66","name":"smoke","dataset_id":"builtin","status":"queued|running|done|failed|cancelled",
 "created":"2026-11-28T03:21:34","started":null,"finished":null,"runtime_sec":0.32,"best_model":"seasonal_naive",
 "error":null,"cancel_requested":false,"percent":100.0,"config":{...full ExperimentConfig...},
 "summary":{...},"log":"..."}
```
In the list endpoint `summary` is brief (`n_cells,n_origins,n_refits,beats_baseline,best_model`) and `log` is null; the detail endpoint
returns the full engine summary (`status, runtime_sec, n_cells, cells[], n_origins, n_refits, first_origin, last_origin,
models{variant:{model,family,use_exog,status,error,fit_time,predict_time,n_fits,folds_done,n_folds,train_window,traceback?}},
best_model, beats_baseline[], covariate_gain[]`) and the log tail (last 20 000 chars).

| endpoint | notes |
|---|---|
| `POST /experiments` | 201 `ExperimentOut` (status queued) |
| `GET /experiments?dataset_id&status&limit` | `ExperimentOut[]`, newest first |
| `GET /experiments/{id}` | `ExperimentOut` (detail) |
| `DELETE /experiments/{id}` | `{"deleted":id}`, removes `storage/experiments/<id>`; 409 while queued/running |
| `POST /experiments/{id}/cancel` | queued -> cancelled at once; running -> `cancel_requested=true`, the worker stops between folds (status becomes cancelled; a model's fit in progress finishes first). 409 if already finished |
| `POST /estimate` | `{"total_sec":377.1,"total_human":"6 min","n_cells":10,"n_origins":7,"n_refits":1,"per_model":[{"variant":"auto_arima","model":"auto_arima","family":"statistical","seconds":129.0,"human":"2 min","calibrated":false}],"calibrated":false,"note":"..."}`. Uses `storage/cache/model_timings.json` (updated by the worker after each finished run) or built-in defaults |

### `GET /experiments/{id}/progress[?stream=1&log_lines=20]`
```json
{"id":"e_68f2d90d","status":"running","cancel_requested":false,"error":null,"percent":33.3,"elapsed_sec":8.8,
 "n_folds":7,"order":["seasonal_naive","auto_arima"],
 "variants":{"seasonal_naive":{"status":"done","folds_done":7,"n_folds":7,"model":"seasonal_naive","family":"baseline","use_exog":false,
             "fit_time":0.002,"predict_time":0.027,"n_fits":1,"train_window":"last 8 weeks","error":null,"last_origin":"2026-09-30 00:00:00"},
             "auto_arima":{"status":"running","folds_done":2,...}},
 "log_tail":["03:21:36 loading 3 cells at freq h", "..."]}
```
Variant status: pending, running, done, failed (with `error`), skipped (with reason), cancelled. With `stream=1` the
response is Server-Sent Events: `event: progress` (data = the JSON above, sent when it changes, checked every second) and a
final `event: end` with `{"status": ...}` when the experiment reaches done/failed/cancelled. The worker writes progress at most once per second.

### Results (404 "no results yet" until forecasts.parquet exists)
- `GET /experiments/{id}/leaderboard?metric=mase&segment=period:ramadan`: `metric` in `mase, mae, rmse, wape, smape, pinball, coverage (closest to 0.8 first), skill (descending), mase_median, mean_rank`; `segment` = `<dimension>:<value>` or omitted/`all`.
```json
{"experiment_id":"e_x","metric":"mase","segment":"all","baseline":"seasonal_naive","horizon":24,
 "segments_available":{"area_type":["rural","suburban","urban"],"period":["normal","ramadan"],"special_day":[..],"event":["event","no event"],"peak":["off-peak","peak"],"horizon":["1-6 h","7-12 h","13-24 h"],"anomaly":["anomaly window","normal"]},
 "rows":[{"rank":1,"model":"prophet+cov","base_model":"prophet","family":"statistical","covariates":true,"status":"done","error":null,
          "fit_time":0.75,"predict_time":2.7,"n_fits":1,"train_window":"last 8 weeks","mae":..,"rmse":..,"wape":..,"smape":..,"mase":0.8,
          "pinball":..,"coverage":0.78,"n_points":1680,"mase_median":..,"mean_rank":1.4,"skill":0.12,
          "<DM test columns from dm_against_baseline>":"...","beats_baseline":true,"is_baseline":false}],
 "covariate_gain":[{"model":"prophet","mase_univariate":..,"mase_covariates":..,"gain":..,"gain_pct":..}]}
```
  Failed/skipped models appear as rows with `status` and `error` and null metrics.
- `GET /experiments/{id}/metrics?by=model|cell|segment|horizon`: `{"experiment_id","by","rows":[...]}`
  - `model`: leaderboard metrics per model (no status columns)
  - `cell`: `{model, cell_id, area_type, mae, rmse, wape, smape, mase, pinball, coverage, n_points}`
  - `segment`: `{dimension, value, model, mase, wape, coverage, skill, mae, rmse, ..., n_points}` for every segment dimension x value x model
  - `horizon`: `{model, step (1..H), mae, rmse, wape, smape, mase, pinball, coverage, n_points}`
- `GET /experiments/{id}/origins`: `{"experiment_id","origins":["2026-09-24T00:00:00",...],"models":[...],"cells":[...]}`
- `GET /experiments/{id}/forecasts?cell_id=C&model=a,b&origin=ISO&history_days=7` (cell required; origin default = last; model default = all):
```json
{"experiment_id":"e_x","cell_id":"200007_2","origin":"2026-09-30T00:00:00","target":"traffic_mb","freq":"h",
 "origins":[...],"models":{"seasonal_naive":{"ds":[24 ISO],"p10":[..],"p50":[..],"p90":[..]}},
 "actual":{"timestamp":[ISO from origin-7d to end of horizon],"y":[..null for outage slots..]},"note":"..."}
```
- `GET /experiments/{id}/export?format=csv&part=bundle|forecasts`: `bundle` (default) is a zip with `leaderboard.csv, covariate_gain.csv, metrics_by_segment.csv, metrics_by_horizon.csv, metrics_by_cell.csv, config.json, run_config.json`; `part=forecasts` is one CSV of all forecast points. `format=html` -> 501 (milestone M8).

## Forecast mode (queue only in M6)

`POST /forecasts` body: `{"dataset_id":"builtin","model":null,"experiment_id":null,"target":"traffic_mb","freq":"h","horizon":24,"cutoff":null,"cells":null,"area_types":null,"n_cells":null,"use_covariates":true,"preset":"standard","threshold_pct":0.8,"weather":"auto"}`
(`model` omitted -> best model of `experiment_id` or of the latest finished experiment on the dataset; 400 if none).
Returns 201 `ForecastOut`: `{"id":"f_ab12cd34","model":"prophet+cov","dataset_id":"builtin","status":"queued|running|done|failed|cancelled","created","started","finished","error","cancel_requested","config":{...},"summary":null,"log":null,"has_results":false}`.

| endpoint | notes |
|---|---|
| `GET /forecasts?dataset_id&limit` | `ForecastOut[]` |
| `GET /forecasts/{id}` | `ForecastOut` with log |
| `POST /forecasts/{id}/cancel`, `DELETE /forecasts/{id}` | same semantics as experiments |
| `GET /forecasts/{id}/forecast?cell_id` | `{"forecast_id","rows":[...]}` from `storage/forecasts/<id>/forecast.parquet`; 404 until it exists |
| `GET /forecasts/{id}/alerts` | `{"forecast_id","threshold_pct","n_alerts","rows":[...]}` from `alerts.csv`; 404 until it exists |
| `GET /forecasts/{id}/export` | zip (forecast.csv, alerts.csv, config.json); 404 until results exist; `format=html` -> 501 |

The worker runs forecast jobs through `forecast_platform.forecasting.forecast.run_forecast(cfg, out_dir[, should_cancel, log])`
(imported lazily; `ForecastConfig.from_dict(config)` or `ForecastConfig(**config)`). While that module does not exist, a
queued forecast ends as `failed` with the message "forecast mode is not available yet: ...".
