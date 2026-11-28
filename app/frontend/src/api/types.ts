// Types of the REST API (backend: app/backend/forecast_platform/api). Timestamps are naive local time strings.

export type AreaType = 'urban' | 'suburban' | 'rural' | 'campus'
export type Freq = '15min' | 'h' | 'D'
export type JobStatus = 'queued' | 'running' | 'done' | 'failed' | 'cancelled'
export type VariantStatus = 'pending' | 'running' | 'done' | 'failed' | 'skipped' | 'cancelled'
export type Family = 'baseline' | 'statistical' | 'machine_learning' | 'deep_learning' | 'foundation'

export interface Dataset {
  id: string
  name: string
  kind: string // builtin | upload
  status: string // pending | ready | invalid
  n_series: number
  n_rows?: number | null
  start?: string | null
  end?: string | null
  base_freq?: string | null
  created?: string | null
  default_target?: string | null
  numeric_columns: string[]
  categorical_columns: string[]
  has_raw?: boolean
  has_ground_truth?: boolean
  has_cells?: boolean
}

export interface ValidationReport {
  format: string // series | raw | builtin
  ok: boolean
  errors?: string[]
  notes?: string[]
  columns?: { name: string; dtype: string }[]
  inferred_freq?: string
  freq_seconds?: number
  start?: string
  end?: string
  n_series?: number
  n_rows?: number
  duplicates?: number
  gaps?: number
  gap_share?: number
  nan_share?: number | Record<string, number>
  negative_values?: number | Record<string, number>
  covariates?: { known_future?: string[]; forecastable?: string[]; past_only?: string[]; static?: string[] }
  target_candidates?: string[]
  default_target?: string | null
  other_columns?: string[]
  [k: string]: unknown
}

export interface UploadResult {
  dataset: Dataset
  validation: ValidationReport
}

export interface Cell {
  cell_id: string
  site_id?: number
  band?: number | string
  bandwidth_mhz?: number
  capacity_mbps?: number
  lat?: number
  lon?: number
  area_type?: AreaType | string
  zone_coverage?: string
  zone_dl_mbps?: number
  is_synthetic?: boolean
  mean_traffic?: number | null
  mean_load_pct?: number | null
  max_load_pct?: number | null
}

export interface CellsResponse {
  dataset_id: string
  target: string
  freq: string
  units?: Record<string, string>
  cells: Cell[]
}

export type SeriesColumns = Record<string, (number | string | null)[]> & { timestamp: string[] }

export interface SeriesResponse {
  dataset_id: string
  cell_ids: string[]
  missing_cells: string[]
  columns: string[]
  base_freq?: string
  freq: string
  downsample: { applied: boolean; points_before: number; note: string | null }
  aggregation_note?: string | null
  series: Record<string, SeriesColumns>
}

export interface PeriodProfiles {
  by: 'period'
  cells: string[] | 'all'
  target: string
  unit: string
  profiles: Record<string, { hour: number[]; mean: (number | null)[]; n_slots: number[] }>
}

export interface WeekdayProfile {
  by: 'weekday'
  cells: string[] | 'all'
  target: string
  unit: string
  period: string | null
  weekdays: string[]
  hours: number[]
  matrix: (number | null)[][]
}

export interface UsageDist {
  n_device_days: number
  mean_mb: number
  percentiles_mb: Record<'p10' | 'p25' | 'p50' | 'p75' | 'p90' | 'p99', number>
  histogram: { edges_mb: number[]; counts: number[] }
}

export interface DevicesSummary {
  sample_files: string[]
  n_rows: number
  note?: string
  usage_mb_per_device_day: { by_device_type: Record<string, UsageDist>; by_service_type: Record<string, UsageDist> }
  mb_per_active_minute: {
    by_device_type: Record<string, number>
    by_service_type: Record<string, number>
    by_device_and_service: Record<string, number>
  }
}

export interface GroundTruthRow {
  cell_id: string
  start: string
  end: string
  kind?: string
  [k: string]: unknown
}

export interface GroundTruth {
  dataset_id: string
  available: boolean
  events: GroundTruthRow[]
  outages: GroundTruthRow[]
  anomalies: GroundTruthRow[]
}

export interface ModelInfo {
  name: string
  label: string
  family: Family | string
  supports_exog: boolean
  supports_quantiles: boolean
  is_global: boolean
  quantile_source: string
  library: string
  presets: Record<string, Record<string, unknown>>
  param_schema?: Record<string, unknown>
  optional: boolean
  available: boolean
  unavailable_reason: string | null
}

export interface CovariateSpec {
  known_future?: string[]
  forecastable?: string[]
  past_only?: string[]
  past_only_lags?: number[] | null
  static?: string[]
}

export interface ExperimentConfig {
  name?: string | null
  dataset_id?: string
  target?: string
  cells?: string[] | null
  area_types?: string[] | null
  n_cells?: number | null
  freq?: Freq
  horizon?: number
  train_start?: string | null
  eval_start?: string
  eval_end?: string
  validation_start?: string
  validation_end?: string
  step?: number
  refit_every?: number
  models?: string[]
  preset?: 'fast' | 'standard'
  model_params?: Record<string, Record<string, unknown>>
  covariates?: { use: boolean; study: boolean; spec: CovariateSpec | null }
  missing?: 'none' | 'linear' | 'seasonal'
  train_windows_weeks?: Record<string, number | null>
  foundation_context?: number
  final_evaluation?: boolean
  baseline?: string
  seed?: number
  n_jobs?: number | null
}

export interface ExperimentSummaryShort {
  n_cells?: number
  n_origins?: number
  n_refits?: number
  beats_baseline?: string[] | number | boolean | null
  best_model?: string | null
  [k: string]: unknown
}

export interface Experiment {
  id: string
  name: string
  dataset_id: string
  status: JobStatus
  created: string
  started?: string | null
  finished?: string | null
  runtime_sec?: number | null
  best_model?: string | null
  error?: string | null
  cancel_requested: boolean
  percent: number
  config: ExperimentConfig
  summary?: ExperimentSummaryShort | null
  log?: string | null
}

export interface Estimate {
  total_sec: number
  total_human: string
  n_cells: number
  n_origins: number
  n_refits: number
  per_model: { variant: string; model: string; family: string; seconds: number; human: string; calibrated: boolean }[]
  calibrated: boolean
  note?: string
}

export interface VariantProgress {
  model?: string
  family?: string
  use_exog?: boolean
  status?: VariantStatus
  error?: string | null
  fit_time?: number
  predict_time?: number
  n_fits?: number
  folds_done?: number
  n_folds?: number
  train_window?: string | null
  missing_note?: string | null
  last_origin?: string
}

export interface Progress {
  id: string
  status: JobStatus | 'deleted'
  cancel_requested: boolean
  error?: string | null
  percent: number
  elapsed_sec: number | null
  n_folds: number
  order: string[]
  variants: Record<string, VariantProgress>
  log_tail: string[]
}

export interface LeaderboardRow {
  rank?: number
  model: string
  base_model: string
  family: string
  covariates: boolean
  status: VariantStatus
  error?: string | null
  fit_time?: number | null
  predict_time?: number | null
  n_fits?: number | null
  train_window?: string | null
  mase?: number | null
  mase_median?: number | null
  mean_rank?: number | null
  mae?: number | null
  rmse?: number | null
  wape?: number | null
  smape?: number | null
  pinball?: number | null
  coverage?: number | null
  skill?: number | null
  n_points?: number | null
  dm_stat?: number | null
  dm_pvalue?: number | null
  beats_baseline?: boolean | null
  is_baseline?: boolean
}

export interface CovariateGainRow {
  model: string
  mase_univariate: number | null
  mase_covariates: number | null
  gain: number | null
  gain_pct: number | null
}

export interface Leaderboard {
  experiment_id: string
  metric: string
  segment: string
  baseline: string
  horizon?: number
  segments_available: Record<string, string[]>
  rows: LeaderboardRow[]
  covariate_gain: CovariateGainRow[]
  /** present (non-null) when requested with ?ensembles=1 */
  ensembles?: EnsembleInfo | null
}

/** Post-hoc ensembles built from the stored fold forecasts (backend evaluation/ensemble.py). */
export interface EnsembleInfo {
  available: boolean
  reason?: string
  variants?: string[]
  description?: Record<string, string>
  notes?: Record<string, string>
  members?: string[]
  top_k?: number
  compute_sec?: number
  per_origin?: { origin: string; fallback: boolean; n_history_points: number; top: string[]; weights: Record<string, number> }[]
}

export type MetricRow = Record<string, number | string | boolean | null> & { model: string }

export interface MetricsResponse {
  experiment_id: string
  by: 'model' | 'cell' | 'segment' | 'horizon'
  rows: MetricRow[]
}

export interface OriginsResponse {
  experiment_id: string
  origins: string[]
  models: string[]
  cells: string[]
}

export interface QuantileSeries {
  ds: string[]
  p10: (number | null)[]
  p50: (number | null)[]
  p90: (number | null)[]
}

export interface ExperimentForecasts {
  experiment_id: string
  cell_id: string
  origin: string
  target: string
  freq: string
  origins: string[]
  models: Record<string, QuantileSeries>
  actual: { timestamp: string[]; y: (number | null)[] }
  note?: string
}

// ---- forecast mode

export interface ForecastConfig {
  dataset_id?: string
  model?: string | null
  experiment_id?: string | null
  target?: string
  freq?: Freq
  horizon?: number
  cutoff?: string | null
  cells?: string[] | null
  area_types?: string[] | null
  n_cells?: number | null
  use_covariates?: boolean
  preset?: 'fast' | 'standard'
  threshold_pct?: number
  weather?: 'auto' | 'forecast_api' | 'simulated'
}

export interface ForecastSummary {
  status?: string
  model?: string
  horizon?: number
  freq?: string
  origin?: string
  last_training_timestamp?: string
  n_cells?: number
  threshold?: number
  n_alerts?: number
  weather_source?: string
  fit_time?: number
  predict_time?: number
  runtime_sec?: number
  train_window?: string
  model_chosen_automatically?: boolean
  [k: string]: unknown
}

export interface ForecastJob {
  id: string
  model?: string | null
  dataset_id: string
  status: JobStatus
  created: string
  started?: string | null
  finished?: string | null
  error?: string | null
  cancel_requested?: boolean
  config: ForecastConfig
  summary?: ForecastSummary | null
  log?: string | null
  has_results?: boolean
  [k: string]: unknown
}

export interface AlertRow {
  cell_id: string
  alert: boolean
  first_crossing: string | null
  hours_over: number
  peak_time: string
  peak_load_p50: number
  peak_load_p90: number
  prob_exceed: number
  area_type?: string
  band?: number | string
  capacity_mbps?: number
  lat?: number
  lon?: number
}

export interface ForecastPoint {
  unique_id: string
  ds: string
  origin?: string
  model?: string
  p10: number | null
  p50: number | null
  p90: number | null
  y?: number | null
  load_p10?: number | null
  load_p50?: number | null
  load_p90?: number | null
  prob_exceed?: number | null
}

// ---- settings

export interface CalendarInfo {
  weekend: string[]
  special_days: { date: string; kind: string; name?: string }[]
  periods: { period: string; start: string; end: string }[]
  [k: string]: unknown
}

export type SystemInfo = Record<string, unknown>

// ---- operations KPIs (GET /datasets/{id}/kpis)

export interface KpiLoadByArea {
  area_type: string
  n_cells: number
  mean_load_pct: number | null
  p95_load_pct: number | null
  peak_load_pct: number | null
  cells_near_capacity: number
}

export interface KpiWindow {
  n_slots: number
  n_cells?: number
  days?: number
  traffic_mb?: number | null
  dl_mb?: number | null
  ul_mb?: number | null
  avg_daily_mb_per_cell?: number | null
  availability_pct?: number | null
  outage_slot_pct?: number | null
  busy_hour?: number
  busy_hour_share_pct?: number
  hourly_profile_mb?: number[]
  mean_active_devices?: number | null
  peak_concurrent_devices?: number | null
  avg_rsrp_dbm?: number | null
  poor_rsrp_pct?: number | null
  p95_load_pct?: number | null
  peak_load_pct?: number | null
  cells_near_capacity?: number
  load_by_area?: KpiLoadByArea[]
}

export interface KpiBenchmark {
  experiment_id: string
  name: string
  finished: string | null
  horizon: number | null
  baseline: string
  baseline_mase: number | null
  best_model: string
  family?: string | null
  mase: number
  wape?: number | null
  coverage?: number | null
  skill_vs_baseline: number | null
  n_models: number
  top: { model: string; mase: number; family?: string | null }[]
}

export interface Kpis {
  dataset_id: string
  freq_seconds: number
  period: { start: string; end: string }
  window_end: string
  thresholds: { near_capacity_p95_load: number; poor_rsrp_dbm: number }
  last7: KpiWindow
  prev7: KpiWindow
  all: KpiWindow
  wow: Record<string, number | null>
  cells: {
    busiest: { cell_id: string; traffic_mb: number; area_type: string | null; wow: number | null }[]
    fastest_growing: { cell_id: string; growth: number; traffic_mb: number; area_type: string | null }[]
  }
  spark: { dates: string[] } & Record<string, (number | null)[] | string[]>
  ground_truth: Record<string, { total: number; last7: number | null; hours_total?: number }> | null
  benchmark: KpiBenchmark | null
}

// ---- results diagnostics (GET /experiments/{id}/diagnostics)
export interface DiagModel {
  model: string
  family: string
  mase: number | null
  mase_pooled: number | null
}

export interface DiagHorizonRow {
  model: string
  step: number
  mase: number | null
  mae: number | null
  bias: number | null
  coverage: number | null
}

export interface DiagCalendarRow {
  model: string
  hour?: number
  weekday?: number
  mase: number | null
  mae: number | null
  n: number
}

export interface DiagCalibrationRow {
  model: string
  coverage: number | null
  below_p10: number | null
  above_p90: number | null
  below_p50: number | null
  pinball_p10: number | null
  pinball_p50: number | null
  pinball_p90: number | null
  pinball: number | null
  mean_width: number | null
  rel_width: number | null
}

export interface DiagWorstCell {
  cell_id: string
  area_type: string
  best_model: string
  best_mase: number | null
  median_mase: number | null
  baseline_mase: number | null
  top_model_mase: number | null
  mean_actual: number | null
}

export interface DiagRuntimeRow {
  model: string
  family: string | null
  runtime_sec: number
  mase: number | null
  pareto: boolean
}

export interface Diagnostics {
  experiment_id: string
  segment: string
  horizon?: number
  freq?: string
  baseline: string
  n_points: number
  models: DiagModel[]
  by_horizon: DiagHorizonRow[]
  by_hour: DiagCalendarRow[]
  by_weekday: DiagCalendarRow[]
  calibration: DiagCalibrationRow[]
  ranks: { unit: string; n_units: number; n_models?: number; rows: { model: string; counts: number[]; mean_rank: number | null; first_share: number | null }[] }
  per_origin: { origin: string; model: string; mase: number | null }[]
  win_rate: { models: string[]; unit: string; n_units: number; matrix: (number | null)[][]; dm_pvalue: (number | null)[][] }
  cells: { per_model: Record<string, number[]>; cell_ids: Record<string, string[]>; worst: DiagWorstCell[]; n_cells: number }
  bias: {
    summary: { model: string; mean_error: number | null; bias_pct: number | null; over_share: number | null }[]
    by_actual: { bin: number; lo: number | null; hi: number | null; mean_actual: number | null; mean_error: Record<string, number | null>; mean_error_pct: Record<string, number | null> }[]
  }
  runtime: DiagRuntimeRow[]
}

// ---------------------------------------------------------------- explainability (tree models)

export type ExplainGroup = 'target_lags' | 'rolling' | 'calendar' | 'special_days' | 'weather' | 'past_covariates' | 'static' | 'other'

export interface ExplainFeature {
  feature: string
  group: ExplainGroup
  gain: number
  gain_share: number
  shap: number | null
  shap_share: number
  shap_signed: number | null
  gain_cv: number | null
  rank: number
}

export interface ExplainDependence {
  feature: string
  group: ExplainGroup
  kind: 'numeric' | 'categorical'
  x: (number | string)[]
  shap: number[]
  hour?: number[]
  categories?: string[]
}

export interface ExplainModel {
  model: string
  base_model: string
  use_exog: boolean
  source: 'backtest' | 'posthoc' | null
  n_features: number
  n_fits: number | null
  fit_origin: string | null
  n_rows: number
  n_captured: number
  sample_start?: string | null
  sample_end?: string | null
  base_value: number | null
  explain_sec: number | null
  features: ExplainFeature[]
  all_features: string[]
  group_shares: { group: ExplainGroup; n_features: number; gain_share: number; shap_share: number }[]
  dependence: Record<string, ExplainDependence>
  by_hour: { hours: number[]; n: number[]; mean: Record<string, number[]>; mean_abs: Record<string, number[]> } | null
}

export interface ExplainResponse {
  experiment_id: string
  status: string
  available: boolean
  version: number | null
  source: 'backtest' | 'posthoc' | null
  created: string | null
  unit_note: string
  groups: ExplainGroup[]
  models: ExplainModel[]
  missing: string[]
  not_tree: { model: string; family: string | null; status: string | null }[]
  can_compute: boolean
  computed?: Record<string, { seconds: number }>
}
