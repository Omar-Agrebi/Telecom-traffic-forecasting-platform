import { fmtNum, fmtPct } from './format'

export const METRICS = ['mase', 'mase_median', 'mean_rank', 'mae', 'rmse', 'wape', 'smape', 'pinball', 'coverage', 'skill'] as const
export type MetricKey = (typeof METRICS)[number]

const PCT = new Set(['wape', 'smape', 'coverage', 'skill', 'gain_pct'])

export function fmtMetric(key: string, v: unknown): string {
  if (typeof v !== 'number' || !Number.isFinite(v)) return '—'
  if (key === 'gain_pct') return `${v.toFixed(1)} %`
  if (PCT.has(key)) return fmtPct(v, 1)
  if (key === 'dm_pvalue') return v < 0.001 ? '< 0.001' : v.toFixed(3)
  if (key === 'mean_rank') return v.toFixed(2)
  if (key === 'mase' || key === 'mase_median') return v.toFixed(3)
  return fmtNum(v, 2)
}

/** true = lower is better, false = higher is better, null = closest to 0.8 (coverage). */
export function lowerIsBetter(key: string): boolean | null {
  if (key === 'coverage') return null
  if (key === 'skill' || key === 'gain' || key === 'gain_pct') return false
  return true
}
