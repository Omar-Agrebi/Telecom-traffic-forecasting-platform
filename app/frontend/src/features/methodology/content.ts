// Static content of the Methodology page. Sources: the generator parameters in generate.py and README sections 4 and 6.

export const EFFECTS: { effect: string; size: string; note: string }[] = [
  { effect: 'Slow growth trend', size: '+1% per month', note: 'Multiplicative on every cell' },
  { effect: 'Holidays and Eid', size: 'Weekend-like profile, +5 to 10%', note: 'From config/calendar.yaml (religious dates marked "verify")' },
  { effect: 'Summer', size: 'Coastal and urban +10%, campus -60%', note: '1 Jul to 31 Aug' },
  { effect: 'School break', size: 'Campus -50%', note: 'Winter and spring breaks' },
  { effect: 'Ramadan', size: 'Low daytime, sharp rise after iftar, peak 22:00-23:00, small sahur bump', note: 'Different hourly profile, more video at night' },
  { effect: 'Rain (> 0.2 mm)', size: '+5%', note: 'Real Open-Meteo precipitation' },
  { effect: 'Heat (> 32 C, afternoon)', size: '+5%', note: 'Real Open-Meteo temperature' },
  { effect: 'Local event at a venue cell', size: '+30 to 80% for 3-4 h', note: '3-5 venue cells: matches on weekend evenings, concerts and festivals in summer' },
]

export const IMPERFECTIONS: { name: string; rate: string; note: string }[] = [
  { name: 'Outages', rate: '~0.3% of cell-days, 1-6 h', note: 'No rows for the cell; slots become NaN (missing, not zero) in cell_view and are excluded from metrics' },
  { name: 'Anomalies', rate: '~0.1% of cell-days, 1-2 h', note: 'Unexplained spike x2-3; kept in the data, logged as ground truth only' },
]

export interface ModelFamily {
  key: string
  name: string
  models: string
  plain: string
  inputs: string
  strengths: string
  weaknesses: string
}

export const FAMILIES: ModelFamily[] = [
  {
    key: 'baseline',
    name: 'Seasonal-naive baseline',
    models: 'seasonal_naive',
    plain: 'Predicts that next hour looks exactly like the same hour one week earlier. It costs nothing to run, so every other model has to beat it to justify its complexity.',
    inputs: 'The cell\'s own history only.',
    strengths: 'No fitting, impossible to misconfigure, hard to beat on very regular traffic.',
    weaknesses: 'Copies last week\'s noise, outages and holidays; ignores trend and weather.',
  },
  {
    key: 'statistical',
    name: 'Statistical',
    models: 'AutoARIMA, AutoETS, Prophet',
    plain: 'Classical models fitted separately to each cell. ARIMA and ETS describe the series by its recent past, trend and daily season. Prophet adds yearly and holiday effects on top of a trend.',
    inputs: 'Own history; Prophet and ARIMA can also take calendar and weather covariates ("+cov").',
    strengths: 'Fast, interpretable, no GPU, good with little data.',
    weaknesses: 'One model per cell, so no sharing between cells; weekly season is approximated by a daily one for ARIMA/ETS.',
  },
  {
    key: 'ml',
    name: 'Machine learning (gradient boosting)',
    models: 'LightGBM, XGBoost',
    plain: 'One global model learns from all cells at once. It sees lagged traffic, hour and weekday, and with covariates also holidays, events, weather and static cell features, then predicts each future hour directly.',
    inputs: 'Lags (>= horizon for past-only features), calendar flags, events, weather, band, area type, capacity.',
    strengths: 'Best accuracy in the benchmark so far, learns cross-cell patterns, quick to train.',
    weaknesses: 'Needs feature engineering; no native uncertainty, so P10/P90 come from quantile models.',
  },
  {
    key: 'deep',
    name: 'Deep learning',
    models: 'LSTM, GRU, N-BEATSx, PatchTST',
    plain: 'Neural networks trained on windows of past traffic from all cells. LSTM and GRU read the history step by step; N-BEATSx stacks blocks that separate trend and seasonality; PatchTST is a transformer that reads the series in patches.',
    inputs: 'Past window of traffic, plus covariates as embeddings (PatchTST: traffic only).',
    strengths: 'Flexible, strong with enough history and covariates.',
    weaknesses: 'Slower, needs a GPU for comfort, more sensitive to settings and random seed.',
  },
  {
    key: 'foundation',
    name: 'Foundation model (zero-shot)',
    models: 'Chronos-Bolt',
    plain: 'A model pre-trained on a huge collection of unrelated time series. It forecasts our cells without any training on them ("zero-shot"), which tests how far general knowledge goes.',
    inputs: 'The recent history window of each cell; no covariates.',
    strengths: 'No training, competitive accuracy, well-calibrated bands.',
    weaknesses: 'Cannot use weather or events; a black box; pre-trained on data we cannot inspect.',
  },
  {
    key: 'ensemble',
    name: 'Ensembles (post-hoc)',
    models: 'ens_mean_top3, ens_median_top3, ens_all_median, ens_stacked',
    plain: 'Combinations of the forecasts the other models already made in the backtest; nothing is refitted. ens_mean_top3 and ens_median_top3 average (or take the median of) the 3 best models; ens_all_median is the median of every non-baseline model; ens_stacked weights every non-baseline model by 1 / MASE. The top 3 and the weights are chosen again at every forecast origin from errors on earlier origins only (targets observed before that origin), so no future information leaks in. The first origin has no history and uses equal weights over all models. P10 and P90 are combined with the same weights as P50 (quantile averaging, also called Vincentization), which keeps P10 <= P50 <= P90.',
    inputs: 'The stored P10/P50/P90 of the member models; MASE uses the same seasonal-naive scale as every other row.',
    strengths: 'Often more robust than any single model; costs a fraction of a second once the members exist.',
    weaknesses: 'Needs every member to run, so its true cost is the sum of their run times; little gain when the members make the same errors; shown only in backtests, not in forecast mode.',
  },
]

export interface MetricDef {
  name: string
  formula: string[]
  plain: string
  better: string
}

export const METRICS: MetricDef[] = [
  { name: 'MASE', formula: ['mean |y - ŷ|', '─────────────────', 'mean |y(t) - y(t-168 h)|  (in-sample, 8 weeks)'], plain: 'Error divided by the error of the weekly seasonal-naive on past data. 1.0 = as good as the baseline; 0.7 = 30% fewer errors. The main ranking metric.', better: 'lower' },
  { name: 'sMAPE', formula: ['100 · mean  2 |y - ŷ| / (|y| + |ŷ|)'], plain: 'Symmetric percentage error. Points where both values are 0 are skipped.', better: 'lower' },
  { name: 'WAPE', formula: ['Σ |y - ŷ|', '──────────', 'Σ |y|'], plain: 'Total absolute error relative to total traffic. Weights busy slots more than quiet ones, so it is stable when some slots are near zero.', better: 'lower' },
  { name: 'RMSE', formula: ['√ mean (y - ŷ)²'], plain: 'Root mean squared error in MB. Punishes large misses (peaks) more than MAE.', better: 'lower' },
  { name: 'Pinball loss', formula: ['mean max( q (y - ŷq), (q - 1)(y - ŷq) )', 'averaged over q = 0.1, 0.5, 0.9'], plain: 'Scores the quantile forecasts (P10, P50, P90). Under-predicting a high quantile is penalised more than over-predicting it.', better: 'lower' },
  { name: 'Coverage', formula: ['share of actuals in [P10, P90]'], plain: 'Ideal value is 80%. Well below means bands are too narrow (overconfident); well above means too wide.', better: 'closer to 80%' },
]

export const GLOSSARY: [string, string][] = [
  ['RSRP', 'Reference Signal Received Power, in dBm. Signal strength a phone sees from a cell; -80 is strong, -110 is weak.'],
  ['eNB / site', 'eNodeB, the LTE base station. One site (tower) usually hosts one to three cells (sectors).'],
  ['Cell', 'One sector of a site on one frequency band. The unit we forecast. ID format: <site>_<local cell>.'],
  ['EARFCN', 'Channel number that identifies the carrier frequency; the band is derived from it.'],
  ['Band', 'LTE frequency band used in Tunisia: 1 (2100 MHz), 3 (1800), 20 (800, long range), 42 (3500 TDD, used for fixed wireless routers).'],
  ['Bandwidth (MHz)', 'Width of the carrier: 5, 10, 15 or 20 MHz. Wider means more capacity.'],
  ['capacity_mbps', 'Assumed cell capacity: bandwidth x 7.5 (FDD bands) or x 5.5 (TDD band 42). An assumption, not a measurement.'],
  ['traffic_mb', 'Forecast target: downlink + uplink megabytes in a slot, summed over all devices of the cell.'],
  ['load_pct', 'traffic_mb x 8 / (capacity_mbps x slot seconds). Share of capacity used on average in the slot.'],
  ['P10 / P50 / P90', 'Quantile forecasts: the traffic is expected below P10 10% of the time, below P50 half of the time, below P90 90% of the time. P10-P90 is an 80% band.'],
  ['Horizon', 'How far ahead a forecast reaches (24 h by default).'],
  ['Origin', 'The moment a forecast is made; models only see data before it.'],
  ['Fold', 'One origin of the rolling backtest and its forecast window.'],
  ['Covariates', 'Extra inputs besides traffic: calendar flags, events, weather, static cell features.'],
  ['Zero-shot', 'Forecasting with a pre-trained model without training it on our data.'],
  ['FWA', 'Fixed wireless access: a home router using the mobile network instead of a fixed line.'],
  ['Outage', 'A period when a cell carried no data. Recorded as missing (NaN), not zero.'],
  ['Seasonal-naive', 'Baseline that repeats the value from one week earlier.'],
]

export const PROVENANCE: { kind: 'real' | 'synthetic' | 'placeholder'; label: string; detail: string }[] = [
  { kind: 'real', label: 'Weather', detail: 'Open-Meteo archive (hourly temperature and precipitation); forecast API in forecast mode.' },
  { kind: 'real', label: 'Calendar', detail: 'Tunisian holidays, Eid, Ramadan, summer and school breaks from config/calendar.yaml (religious dates still to verify).' },
  { kind: 'synthetic', label: 'Cells', detail: 'The 100 cells are synthetic fallback cells in Greater Tunis. Nothing was scraped from CellMapper.' },
  { kind: 'placeholder', label: 'nPerf coverage and speed', detail: 'zone_coverage and zone_dl_mbps are placeholders by area type, not measurements.' },
  { kind: 'synthetic', label: 'Devices, sessions, usage', detail: 'No public source exists; simulated (10,000 devices, 15-minute buckets).' },
]
