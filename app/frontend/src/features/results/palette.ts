/**
 * One colour per model, the same on every results chart.
 *
 * Hue = model family (baseline grey, statistical blues, machine learning oranges, deep learning greens,
 * foundation purples, post-hoc ensembles teal). Each base model has a pair of shades: the lighter one for the univariate
 * variant, the stronger one for "+cov". All shades are mid-lightness so they read on both the light
 * and the dark card background.
 */

export const FAMILY_COLORS: Record<string, string> = {
  baseline: '#8B9099',
  statistical: '#3F78E0',
  machine_learning: '#F07D1A',
  deep_learning: '#25A35F',
  foundation: '#A05CC8',
  ensemble: '#0E9AA7',
}

const MODEL_SHADES: Record<string, [string, string]> = {
  seasonal_naive: ['#8B9099', '#6E737C'],
  auto_arima: ['#6B9BF2', '#3466CF'],
  auto_ets: ['#45B7DB', '#1E87AB'],
  prophet: ['#9393F2', '#5D5DD6'],
  lightgbm: ['#FFA24F', '#E36A00'],
  xgboost: ['#E8BC3C', '#B8870B'],
  gru: ['#62CC8E', '#1E9D57'],
  lstm: ['#A8CC52', '#6F9B1F'],
  nbeatsx: ['#4FC2B2', '#168F80'],
  nbeats: ['#4FC2B2', '#168F80'],
  patchtst: ['#90D2A0', '#4C9F5E'],
  chronos_bolt: ['#C57EE2', '#9A4DC0'],
  chronos: ['#C57EE2', '#9A4DC0'],
  timesfm: ['#E77EB3', '#C2185B'],
  // post-hoc ensembles (teal, one shade each)
  ens_mean_top3: ['#0E9AA7', '#0E9AA7'],
  ens_median_top3: ['#36C5CF', '#36C5CF'],
  ens_all_median: ['#0A6E78', '#0A6E78'],
  ens_stacked: ['#6FD8D0', '#6FD8D0'],
}

const FAMILY_FALLBACK: Record<string, string[]> = {
  baseline: ['#8B9099', '#A3A7AE'],
  statistical: ['#3F78E0', '#5AA9E6', '#7A7AE6'],
  machine_learning: ['#F07D1A', '#D9A21B', '#E0603A'],
  deep_learning: ['#25A35F', '#7FB33A', '#2BA69A'],
  foundation: ['#A05CC8', '#D0609E', '#7E57C2'],
  ensemble: ['#0E9AA7', '#36C5CF', '#0A6E78'],
}

const OTHER = ['#8E6C5A', '#5C8A99', '#A07D2C', '#6C7FA8']

function hash(s: string): number {
  let h = 0
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0
  return Math.abs(h)
}

export function baseName(model: string): string {
  return model.endsWith('+cov') ? model.slice(0, -4) : model
}

/** Stable colour for a model variant name such as "lightgbm+cov". `family` is used for unknown models. */
export function modelColor(model: string, family?: string | null): string {
  const cov = model.endsWith('+cov')
  const base = baseName(model)
  const pair = MODEL_SHADES[base]
  if (pair) return pair[cov ? 1 : 0]
  const list = (family && FAMILY_FALLBACK[family]) || OTHER
  return list[hash(base) % list.length]
}

export function familyColor(family: string | null | undefined): string {
  return (family && FAMILY_COLORS[family]) || OTHER[0]
}

/** Sequential scale for "lower is better" heatmaps (low = pale, high = strong). */
export function seqColors(dark: boolean): string[] {
  return dark ? ['#2a2a30', '#7a4a1f', '#ff8a1f', '#ffd2a6'] : ['#fff5ec', '#ffc48f', '#ff7900', '#8a3a00']
}

/** Diverging scale around 50 % for win rates: blue (loses) - neutral - orange (wins). */
export function divColors(dark: boolean): string[] {
  return dark ? ['#4f7fd6', '#2a2a30', '#ff8a1f'] : ['#2463c9', '#f1f1f3', '#ff7900']
}

/** Label style that stays legible on any heatmap fill in both themes. */
export function cellLabel(dark: boolean) {
  return dark
    ? { color: '#f4f4f6', textBorderColor: 'rgba(0,0,0,0.65)', textBorderWidth: 2, fontSize: 10 }
    : { color: '#18181b', textBorderColor: 'rgba(255,255,255,0.8)', textBorderWidth: 2, fontSize: 10 }
}

/** One colour per explainability feature group (Explainability tab). */
export const GROUP_COLORS: Record<string, string> = {
  target_lags: '#F07D1A',
  rolling: '#E8BC3C',
  calendar: '#3F78E0',
  special_days: '#A05CC8',
  weather: '#25A35F',
  past_covariates: '#D0609E',
  static: '#8E6C5A',
  other: '#8B9099',
}

export const groupColor = (g: string) => GROUP_COLORS[g] ?? GROUP_COLORS.other
