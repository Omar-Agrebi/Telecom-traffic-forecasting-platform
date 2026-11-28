import type { AlertRow, ForecastPoint } from '@/api/types'

const Z90 = 1.2815515655446004

/** Standard normal CDF (Abramowitz-Stegun 7.1.26 erf approximation, error < 1.5e-7). */
export function normCdf(x: number): number {
  const z = Math.abs(x) / Math.SQRT2
  const tt = 1 / (1 + 0.3275911 * z)
  const y = 1 - ((((1.061405429 * tt - 1.453152027) * tt + 1.421413741) * tt - 0.284496736) * tt + 0.254829592) * tt * Math.exp(-z * z)
  return x >= 0 ? 0.5 * (1 + y) : 0.5 * (1 - y)
}

/** P(load > thr) from P10/P50/P90 with the backend's split-normal assumption (forecasting/alerts.py). */
export function probExceed(p10: number, p50: number, p90: number, thr: number): number {
  const sHi = Math.max((p90 - p50) / Z90, 1e-12)
  const sLo = Math.max((p50 - p10) / Z90, 1e-12)
  return thr >= p50 ? 1 - normCdf((thr - p50) / sHi) : 1 - normCdf((thr - p50) / sLo)
}

export interface CellAlert extends AlertRow {
  n_steps: number
}

/** Recompute the alert table from forecast points at any threshold (same rules as the backend). */
export function computeAlerts(points: ForecastPoint[], thr: number, base: Map<string, AlertRow>): CellAlert[] {
  const by = new Map<string, ForecastPoint[]>()
  for (const p of points) {
    const arr = by.get(p.unique_id) ?? []
    arr.push(p)
    by.set(p.unique_id, arr)
  }
  const out: CellAlert[] = []
  for (const [cell, pts] of by) {
    pts.sort((a, b) => (a.ds < b.ds ? -1 : 1))
    let first: string | null = null
    let over = 0
    let peak = -Infinity
    let peakTime = pts[0]?.ds ?? ''
    let peak50 = -Infinity
    let prob = 0
    for (const p of pts) {
      const l10 = p.load_p10 ?? NaN
      const l50 = p.load_p50 ?? NaN
      const l90 = p.load_p90 ?? NaN
      if (l90 > thr) {
        over++
        first ??= p.ds
      }
      if (l90 > peak) {
        peak = l90
        peakTime = p.ds
      }
      if (l50 > peak50) peak50 = l50
      if (Number.isFinite(l10) && Number.isFinite(l50) && Number.isFinite(l90)) prob = Math.max(prob, probExceed(l10, l50, l90, thr))
    }
    const b = base.get(cell)
    out.push({
      ...(b ?? {}),
      cell_id: cell,
      alert: over > 0,
      first_crossing: first,
      hours_over: over,
      peak_time: peakTime,
      peak_load_p50: peak50,
      peak_load_p90: peak,
      prob_exceed: prob,
      n_steps: pts.length,
    })
  }
  return out.sort((a, b) => Number(b.alert) - Number(a.alert) || b.prob_exceed - a.prob_exceed || b.peak_load_p90 - a.peak_load_p90)
}

export type Severity = 'critical' | 'warning' | 'watch' | 'ok'

/**
 * Severity of a cell at threshold `thr` (fractions of capacity).
 * critical: likely (P >= 50 %) or the P90 reaches full capacity; warning: P90 over the threshold;
 * watch: not over yet but the P90 peak is within 15 % of the threshold; ok otherwise.
 */
export function severity(r: Pick<AlertRow, 'alert' | 'prob_exceed' | 'peak_load_p90'>, thr: number): Severity {
  if (r.alert) return r.prob_exceed >= 0.5 || r.peak_load_p90 >= 1 ? 'critical' : 'warning'
  return r.peak_load_p90 >= thr * 0.85 ? 'watch' : 'ok'
}

export const SEVERITY_ORDER: Record<Severity, number> = { critical: 0, warning: 1, watch: 2, ok: 3 }
