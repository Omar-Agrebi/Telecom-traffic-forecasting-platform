/** KPI numbers and plain-language findings derived from the leaderboard and diagnostics. */
import type { CovariateGainRow, Diagnostics, LeaderboardRow } from '@/api/types'
import { fmt, label, t } from '@/i18n'
import { fmtSeconds } from '@/lib/format'
import { fmtMetric } from '@/lib/metrics'

export interface ResultKpis {
  best?: LeaderboardRow
  second?: LeaderboardRow
  baseline?: LeaderboardRow
  nModels: number
  nBeat: number
  nFailed: number
  failed: string[]
  totalRuntime: number | null
  medianRuntime: number | null
  efficient?: { model: string; runtime: number; mase: number }
  nCalibrated: number
}

const runtimeOf = (r: LeaderboardRow) => (r.fit_time ?? 0) + (r.predict_time ?? 0)

function median(xs: number[]): number | null {
  if (!xs.length) return null
  const s = [...xs].sort((a, b) => a - b)
  const m = Math.floor(s.length / 2)
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2
}

/** Post-hoc ensemble rows (family `ensemble`) are not single models: KPIs and most findings skip them. */
export const isEnsemble = (r: { family?: string | null }) => r.family === 'ensemble'

/** Rows that finished, sorted by MASE. */
export function rankedRows(rows: LeaderboardRow[]): LeaderboardRow[] {
  return rows.filter((r) => r.status === 'done' && r.mase != null).sort((a, b) => (a.mase as number) - (b.mase as number))
}

export function computeKpis(allRows: LeaderboardRow[], runtimeSec?: number | null): ResultKpis {
  const rows = allRows.filter((r) => !isEnsemble(r))
  const ok = rankedRows(rows)
  const nonBase = ok.filter((r) => !r.is_baseline)
  const best = nonBase[0] ?? ok[0]
  const second = nonBase[1]
  const baseline = ok.find((r) => r.is_baseline)
  const failed = rows.filter((r) => r.status !== 'done').map((r) => r.model)
  const runtimes = ok.map(runtimeOf)
  let efficient: ResultKpis['efficient']
  if (best?.mase != null) {
    const near = ok.filter((r) => !r.is_baseline && (r.mase as number) <= (best.mase as number) * 1.02)
    const f = near.sort((a, b) => runtimeOf(a) - runtimeOf(b))[0]
    if (f) efficient = { model: f.model, runtime: runtimeOf(f), mase: f.mase as number }
  }
  return {
    best,
    second,
    baseline,
    nModels: nonBase.length,
    nBeat: nonBase.filter((r) => r.beats_baseline).length,
    nFailed: failed.length,
    failed,
    totalRuntime: runtimeSec ?? (runtimes.length ? runtimes.reduce((a, b) => a + b, 0) : null),
    medianRuntime: median(runtimes),
    efficient,
    nCalibrated: ok.filter((r) => r.coverage != null && Math.abs(r.coverage - 0.8) <= 0.05).length,
  }
}

export type FindingTone = 'good' | 'bad' | 'neutral'
export interface Finding {
  tone: FindingTone
  text: string
}

/** Hour shared by every origin when the horizon fits in one day (lead time = hour of day), else null. */
export function horizonConfounded(diag: Diagnostics): number | null {
  const hours = new Set(diag.per_origin.map((r) => Number(r.origin.slice(11, 13))))
  const steps = diag.by_horizon.reduce((a, r) => Math.max(a, r.step), 0)
  const stepH = diag.freq === '15min' ? 0.25 : diag.freq === 'D' ? 24 : 1
  return hours.size === 1 && steps * stepH <= 24 ? [...hours][0] : null
}

const pct = (x: number, d = 1) => `${(x * 100).toFixed(d)} %`

/** Plain-language findings, most important first. */
/** Best ensemble vs best single model, as an honest sentence (beats / ties within 0.5 % / loses). */
export function ensembleFinding(allRows: LeaderboardRow[], best: LeaderboardRow | undefined, diag?: Diagnostics | null): Finding | null {
  const ens = rankedRows(allRows).filter(isEnsemble)[0]
  if (!ens || ens.mase == null || best?.mase == null || best.is_baseline) return null
  const rel = (ens.mase - best.mase) / best.mase // < 0: ensemble better
  let p = ''
  if (diag) {
    const w = diag.win_rate
    const i = w.models.indexOf(ens.model)
    const j = w.models.indexOf(best.model)
    const pv = i >= 0 && j >= 0 ? w.dm_pvalue[i][j] : null
    if (pv != null) p = fmt(t.resultsX.f.ensP, { p: fmtMetric('dm_pvalue', pv) })
  }
  const vars = { ens: ens.model, mase: fmtMetric('mase', ens.mase), best: best.model, mb: fmtMetric('mase', best.mase), pct: pct(Math.abs(rel)), p, desc: t.resultsX.f.ensName[ens.model] ?? ens.model }
  if (Math.abs(rel) < 0.005) return { tone: 'neutral', text: fmt(t.resultsX.f.ensTie, vars) }
  return rel < 0 ? { tone: 'good', text: fmt(t.resultsX.f.ensBeats, vars) } : { tone: 'neutral', text: fmt(t.resultsX.f.ensLoses, vars) }
}

export function buildFindings(allRows: LeaderboardRow[], gain: CovariateGainRow[], baselineName: string, diag?: Diagnostics | null, labels?: Record<string, string>): Finding[] {
  const out: Finding[] = []
  const rows = allRows.filter((r) => !isEnsemble(r))
  const k = computeKpis(rows)
  const ok = rankedRows(rows)
  const { best, second } = k
  if (!best) return out

  if (best.mase != null && best.skill != null && !best.is_baseline) {
    out.push({ tone: best.skill > 0 ? 'good' : 'bad', text: fmt(t.resultsX.f.best, { best: best.model, mase: fmtMetric('mase', best.mase), skill: pct(best.skill), baseline: baselineName }) })
  }
  const ensF = ensembleFinding(allRows, best, diag)
  if (ensF) out.push(ensF)
  if (k.nModels) {
    if (k.nBeat === k.nModels) out.push({ tone: 'good', text: fmt(t.resultsX.f.beatAll, { n: k.nModels }) })
    else if (k.nBeat === 0) out.push({ tone: 'bad', text: t.resultsX.f.noneBeat })
    else {
      const worse = ok.filter((r) => !r.is_baseline && !r.beats_baseline).map((r) => r.model)
      out.push({ tone: 'neutral', text: fmt(t.resultsX.f.beatSome, { n: k.nBeat, total: k.nModels, worse: worse.join(', ') }) })
    }
  }
  if (k.nFailed) out.push({ tone: 'bad', text: fmt(t.resultsX.f.failed, { n: k.nFailed, models: k.failed.join(', ') }) })

  // significance of the lead (DM between best and runner-up from the diagnostics)
  if (diag && second) {
    const w = diag.win_rate
    const i = w.models.indexOf(best.model)
    const j = w.models.indexOf(second.model)
    const p = i >= 0 && j >= 0 ? w.dm_pvalue[i][j] : null
    if (p != null) out.push({ tone: p < 0.05 ? 'good' : 'neutral', text: fmt(p < 0.05 ? t.resultsX.f.sig : t.resultsX.f.notSig, { best: best.model, second: second.model, p: fmtMetric('dm_pvalue', p) }) })
    const b = w.models.indexOf(baselineName)
    const wr = i >= 0 && b >= 0 ? w.matrix[i][b] : null
    if (wr != null) out.push({ tone: wr >= 0.5 ? 'good' : 'bad', text: fmt(t.resultsX.f.winRate, { best: best.model, pct: pct(wr, 0) }) })
  }

  // best per family
  const fam = new Map<string, LeaderboardRow>()
  for (const r of ok) if (!r.is_baseline && !fam.has(r.family)) fam.set(r.family, r)
  if (fam.size > 1) {
    out.push({ tone: 'neutral', text: fmt(t.resultsX.f.family, { list: [...fam.values()].map((r) => `${label(t.family, r.family)} ${r.model} (${fmtMetric('mase', r.mase)})`).join(', ') }) })
  }

  // covariate gain per family
  const famOf = new Map(rows.map((r) => [r.base_model, r.family]))
  const byFam = new Map<string, CovariateGainRow[]>()
  for (const g of gain) {
    if (g.gain_pct == null) continue
    const f = famOf.get(g.model) ?? '?'
    byFam.set(f, [...(byFam.get(f) ?? []), g])
  }
  for (const [f, gs] of byFam) {
    const avg = gs.reduce((a, g) => a + (g.gain_pct as number), 0) / gs.length
    const models = gs.map((g) => `${labels?.[g.model] ?? g.model} ${(g.gain_pct as number) >= 0 ? '+' : ''}${(g.gain_pct as number).toFixed(1)} %`).join(', ')
    out.push({ tone: avg >= 0 ? 'good' : 'bad', text: fmt(avg >= 0 ? t.resultsX.f.covHelp : t.resultsX.f.covHurt, { family: label(t.family, f), pct: `${Math.abs(avg).toFixed(1)} %`, models }) })
  }

  if (diag) {
    // horizon growth for the best model
    const hz = diag.by_horizon.filter((r) => r.model === best.model && r.mase != null).sort((a, b) => a.step - b.step)
    if (hz.length >= 6) {
      const first = hz.slice(0, 3).reduce((a, r) => a + (r.mase as number), 0) / 3
      const last = hz.slice(-3).reduce((a, r) => a + (r.mase as number), 0) / 3
      const g = first > 0 ? last / first - 1 : 0
      out.push({ tone: 'neutral', text: fmt(Math.abs(g) < 0.1 ? t.resultsX.f.horizonFlat : t.resultsX.f.horizon, { best: best.model, pct: `${g >= 0 ? '+' : ''}${(g * 100).toFixed(0)} %` }) })
      const conf = horizonConfounded(diag)
      if (conf != null) out.push({ tone: 'neutral', text: fmt(t.resultsX.f.confounded, { h: String(conf).padStart(2, '0') }) })
    }
    // hardest hour
    const hr = diag.by_hour.filter((r) => r.model === best.model && r.mase != null)
    if (hr.length >= 12) {
      const worst = hr.reduce((a, b) => ((b.mase as number) > (a.mase as number) ? b : a))
      const avg = hr.reduce((a, r) => a + (r.mase as number), 0) / hr.length
      out.push({ tone: 'neutral', text: fmt(t.resultsX.f.hardHour, { best: best.model, hour: String(worst.hour).padStart(2, '0'), mase: fmtMetric('mase', worst.mase), avg: fmtMetric('mase', avg) }) })
    }
    // hardest cell
    const hc = diag.cells.worst[0]
    if (hc && diag.cells.n_cells > 3) out.push({ tone: 'neutral', text: fmt(t.resultsX.f.hardCell, { cell: hc.cell_id, area: label(t.area, hc.area_type), mase: fmtMetric('mase', hc.median_mase) }) })
  }

  // calibration
  out.push({ tone: k.nCalibrated >= ok.length / 2 ? 'good' : 'neutral', text: fmt(t.resultsX.f.calibrated, { n: k.nCalibrated, total: ok.length }) })
  const covs = ok.filter((r) => r.coverage != null)
  const worstCov = covs.sort((a, b) => Math.abs((b.coverage as number) - 0.8) - Math.abs((a.coverage as number) - 0.8))[0]
  if (worstCov && Math.abs((worstCov.coverage as number) - 0.8) > 0.05) {
    const over = (worstCov.coverage as number) < 0.8
    out.push({ tone: 'bad', text: fmt(over ? t.resultsX.f.overconf : t.resultsX.f.underconf, { model: worstCov.model, cov: fmtMetric('coverage', worstCov.coverage) }) })
  }

  // bias
  if (diag) {
    const big = diag.bias.summary.filter((b) => b.bias_pct != null && Math.abs(b.bias_pct) >= 5).sort((a, b) => Math.abs(b.bias_pct as number) - Math.abs(a.bias_pct as number))
    for (const b of big.slice(0, 2)) {
      out.push({ tone: 'bad', text: fmt(t.resultsX.f.bias, { model: b.model, dir: (b.bias_pct as number) > 0 ? t.resultsX.f.over : t.resultsX.f.under, pct: `${Math.abs(b.bias_pct as number).toFixed(1)} %` }) })
    }
  }

  // efficiency
  if (k.efficient && k.efficient.model !== best.model) {
    out.push({ tone: 'good', text: fmt(t.resultsX.f.efficient, { fast: k.efficient.model, t: fmtSeconds(k.efficient.runtime), tb: fmtSeconds(runtimeOf(best)), best: best.model }) })
  }
  return out
}

// --------------------------------------------------------------------------- model filter presets

export type ModelPreset = 'all' | 'top' | 'family' | 'custom'

/** Models for a preset. `order` is sorted best first; `families` maps model -> family. */
export function presetModels(preset: ModelPreset, order: string[], families: Record<string, string>, baseline: string): string[] {
  if (preset === 'top') {
    const top = order.filter((m) => m !== baseline).slice(0, 5)
    return order.filter((m) => top.includes(m) || m === baseline)
  }
  if (preset === 'family') {
    const seen = new Set<string>()
    return order.filter((m) => {
      const f = families[m] ?? '?'
      if (m === baseline) return true
      if (seen.has(f)) return false
      seen.add(f)
      return true
    })
  }
  return order
}
