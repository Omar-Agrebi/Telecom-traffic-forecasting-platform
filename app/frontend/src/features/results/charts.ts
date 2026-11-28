import type { EChartsOption } from 'echarts'
import type { DiagCalendarRow, DiagCalibrationRow, DiagHorizonRow, DiagRuntimeRow, Diagnostics, LeaderboardRow } from '@/api/types'
import { fmt, t } from '@/i18n'
import { fmtNum, fmtSeconds } from '@/lib/format'
import { fmtMetric } from '@/lib/metrics'
import { quantile } from '@/lib/utils'
import { cellLabel, divColors, FAMILY_COLORS, modelColor, seqColors } from './palette'

const BASE_GREY = FAMILY_COLORS.baseline
const done = (rows: LeaderboardRow[]) => rows.filter((r) => r.status === 'done' && r.mase != null)
const num = (r: unknown, k: string) => (r as Record<string, unknown>)[k] as number | null | undefined
const GRID_LEFT = 132
const axisModel = { width: 122, overflow: 'truncate' as const }
const dashed = (v: number, axis: 'x' | 'y', text?: string) => ({
  symbol: 'none',
  silent: true,
  lineStyle: { type: 'dashed' as const, color: BASE_GREY },
  label: { formatter: text ?? String(v), color: BASE_GREY },
  data: [axis === 'x' ? { xAxis: v } : { yAxis: v }],
})

// --------------------------------------------------------------------------- leaderboard

export function maseBarOption(rows: LeaderboardRow[], metric = 'mase'): EChartsOption {
  const rs = done(rows)
    .filter((r) => num(r, metric) != null)
    .sort((a, b) => Number(num(a, metric)) - Number(num(b, metric)))
  if (metric === 'skill' || metric === 'coverage') rs.reverse()
  return {
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, valueFormatter: (v) => fmtMetric(metric, v) },
    grid: { left: GRID_LEFT, right: 56, top: 12, bottom: 32 },
    yAxis: { type: 'category', data: rs.map((r) => r.model), inverse: true, axisLabel: axisModel },
    xAxis: { type: 'value', name: t.metrics[metric] ?? metric, nameLocation: 'middle', nameGap: 22, scale: metric !== 'mase' && metric !== 'skill' },
    series: [
      {
        type: 'bar',
        data: rs.map((r) => ({
          value: num(r, metric),
          itemStyle: { color: modelColor(r.model, r.family), opacity: r.is_baseline || r.beats_baseline ? 1 : 0.45, borderRadius: [0, 3, 3, 0] },
        })),
        label: { show: true, position: 'right', formatter: (p) => fmtMetric(metric, p.value) },
        markLine: metric === 'mase' ? dashed(1, 'x', '1.0') : metric === 'coverage' ? dashed(0.8, 'x', '80 %') : undefined,
      },
    ],
  }
}

/** Per-cell distribution (boxplot) per model, one colour per model. */
export function maseBoxOption(perModel: Record<string, number[]>, order: string[], metric = 'mase'): EChartsOption {
  const models = order.filter((m) => perModel[m]?.length)
  const stats = models.map((m) => {
    const xs = [...perModel[m]].sort((a, b) => a - b)
    const q1 = quantile(xs, 0.25)
    const q3 = quantile(xs, 0.75)
    const iqr = q3 - q1
    const lo = xs.find((x) => x >= q1 - 1.5 * iqr) ?? xs[0]
    const hi = [...xs].reverse().find((x) => x <= q3 + 1.5 * iqr) ?? xs[xs.length - 1]
    return { box: [lo, q1, quantile(xs, 0.5), q3, hi], outliers: xs.filter((x) => x < lo || x > hi), n: xs.length }
  })
  return {
    tooltip: {
      trigger: 'item',
      formatter: (p: unknown) => {
        const q = p as { seriesType: string; name: string; value: number[]; dataIndex: number }
        if (q.seriesType === 'boxplot') {
          const [, lo, q1, med, q3, hi] = q.value
          return `<b>${q.name}</b> (${stats[q.dataIndex].n} ${t.common.cells})<br/>median ${fmtNum(med, 3)}<br/>Q1–Q3 ${fmtNum(q1, 3)} – ${fmtNum(q3, 3)}<br/>whiskers ${fmtNum(lo, 3)} – ${fmtNum(hi, 3)}`
        }
        return `${models[q.value[0]]}: ${fmtNum(q.value[1], 3)}`
      },
    },
    grid: { left: 56, right: 16, top: 16, bottom: 86 },
    xAxis: { type: 'category', data: models, axisLabel: { rotate: 35, interval: 0 } },
    yAxis: { type: 'value', name: t.metrics[metric] ?? metric, scale: true },
    series: [
      {
        type: 'boxplot',
        data: stats.map((s, i) => ({ value: s.box, itemStyle: { color: modelColor(models[i]) + '33', borderColor: modelColor(models[i]), borderWidth: 1.5 } })),
        markLine: metric === 'mase' ? dashed(1, 'y', '1.0') : undefined,
      },
      { type: 'scatter', symbolSize: 5, itemStyle: { color: BASE_GREY }, data: stats.flatMap((s, i) => s.outliers.map((v) => [i, v])) },
    ],
  }
}

// --------------------------------------------------------------------------- cost

/** Accuracy vs run time; the Pareto front (nothing faster is as accurate) is joined by a line. */
export function paretoOption(rows: DiagRuntimeRow[], dark = false): EChartsOption {
  const rs = rows.filter((r) => r.mase != null)
  const front = rs.filter((r) => r.pareto).sort((a, b) => a.runtime_sec - b.runtime_sec)
  return {
    tooltip: {
      trigger: 'item',
      formatter: (p: unknown) => {
        const d = (p as { data: { name?: string; value: [number, number]; pareto?: boolean } }).data
        if (!d.name) return ''
        return `<b>${d.name}</b>${d.pareto ? ` · ${t.resultsX.pareto}` : ''}<br/>MASE ${fmtMetric('mase', d.value[1])}<br/>${t.resultsX.runtime}: ${fmtSeconds(d.value[0])}`
      },
    },
    grid: { left: 56, right: 110, top: 16, bottom: 44 },
    xAxis: { type: 'log', name: t.results.runtimeAxis, nameLocation: 'middle', nameGap: 26 },
    yAxis: { type: 'value', name: 'MASE', scale: true },
    series: [
      {
        type: 'line',
        step: 'end',
        silent: true,
        symbol: 'none',
        lineStyle: { type: 'dashed', width: 1.5, color: BASE_GREY },
        data: front.map((r) => [Math.max(0.001, r.runtime_sec), r.mase]),
        z: 1,
      },
      {
        type: 'scatter',
        z: 2,
        labelLayout: { hideOverlap: true },
        label: { show: true, position: 'right', formatter: (p) => (p.data as { name: string }).name, fontSize: 10 },
        data: rs.map((r) => ({
          name: r.model,
          pareto: r.pareto,
          value: [Math.max(0.001, r.runtime_sec), r.mase as number],
          symbolSize: r.pareto ? 15 : 10,
          itemStyle: { color: modelColor(r.model, r.family), borderColor: r.pareto ? (dark ? '#f4f4f6' : '#18181b') : 'transparent', borderWidth: r.pareto ? 1.5 : 0, opacity: r.pareto ? 1 : 0.75 },
        })),
      },
    ],
  }
}

// --------------------------------------------------------------------------- error structure

export function horizonLineOption(rows: DiagHorizonRow[], metric: 'mase' | 'mae' | 'bias' | 'coverage', models: string[], stepHours = 1): EChartsOption {
  const steps = Array.from(new Set(rows.map((r) => r.step))).sort((a, b) => a - b)
  const by = new Map(rows.map((r) => [`${r.model}|${r.step}`, r]))
  const isPct = metric === 'coverage'
  return {
    tooltip: { trigger: 'axis', valueFormatter: (v) => (isPct ? fmtMetric('coverage', v) : fmtNum(v as number, 3)) },
    legend: { top: 0, type: 'scroll' },
    grid: { left: 60, right: 16, top: 60, bottom: 42 },
    xAxis: { type: 'category', data: steps.map((s) => (stepHours === 1 ? `${s}` : fmtNum(s * stepHours, 2))), name: t.resultsX.leadTime, nameLocation: 'middle', nameGap: 26 },
    yAxis: { type: 'value', name: t.resultsX.horizonMetric[metric], scale: true, ...(isPct ? { axisLabel: { formatter: (v: number) => `${Math.round(v * 100)}%` } } : {}) },
    series: models.map((m) => ({
      name: m,
      type: 'line',
      showSymbol: false,
      lineStyle: { width: 2 },
      itemStyle: { color: modelColor(m) },
      data: steps.map((s) => by.get(`${m}|${s}`)?.[metric] ?? null),
      markLine: metric === 'coverage' && m === models[0] ? dashed(0.8, 'y', '80 %') : metric === 'bias' && m === models[0] ? dashed(0, 'y', '0') : undefined,
    })),
  }
}

/** Heatmap model x hour (or weekday). mode 'rel' divides by the baseline's value in the same column. */
export function calendarHeatmapOption(rows: DiagCalendarRow[], key: 'hour' | 'weekday', models: string[], baseline: string, mode: 'abs' | 'rel', dark: boolean): EChartsOption {
  const cols = key === 'hour' ? Array.from({ length: 24 }, (_, i) => i) : Array.from({ length: 7 }, (_, i) => i)
  const present = new Set(rows.map((r) => r[key] as number))
  const xs = cols.filter((c) => present.has(c))
  const val = new Map(rows.map((r) => [`${r.model}|${r[key]}`, r.mase]))
  const data: [number, number, number | null][] = []
  models.forEach((m, yi) =>
    xs.forEach((c, xi) => {
      const v = val.get(`${m}|${c}`)
      const b = val.get(`${baseline}|${c}`)
      const out = v == null ? null : mode === 'rel' ? (b ? v / b : null) : v
      data.push([xi, yi, out])
    }),
  )
  const vals = data.map((d) => d[2]).filter((v): v is number => v != null)
  const lo = vals.length ? Math.min(...vals) : 0
  const hi = vals.length ? Math.max(...vals) : 1
  const xLabels = xs.map((c) => (key === 'hour' ? String(c).padStart(2, '0') : t.resultsX.weekdays[c]))
  return {
    tooltip: {
      formatter: (p: unknown) => {
        const d = (p as { data: [number, number, number | null] }).data
        return `<b>${models[d[1]]}</b> · ${xLabels[d[0]]}${key === 'hour' ? ':00' : ''}<br/>${mode === 'rel' ? t.resultsX.relToBaseline : 'MASE'}: ${fmtNum(d[2] as number, 3)}`
      },
    },
    grid: { left: GRID_LEFT, right: 16, top: 8, bottom: 70 },
    xAxis: { type: 'category', data: xLabels, splitArea: { show: false }, axisTick: { show: false }, name: key === 'hour' ? t.resultsX.hourOfDay : t.resultsX.weekday, nameLocation: 'middle', nameGap: 24 },
    yAxis: { type: 'category', data: models, inverse: true, axisLabel: axisModel, axisTick: { show: false } },
    visualMap: {
      min: lo,
      max: hi,
      calculable: true,
      orient: 'horizontal',
      left: 'center',
      bottom: 0,
      itemHeight: 140,
      itemWidth: 10,
      precision: 2,
      inRange: { color: seqColors(dark) },
      textStyle: { color: dark ? '#c9c9d0' : '#3f3f46' },
    },
    series: [
      {
        type: 'heatmap',
        data,
        label: { show: key === 'weekday' || models.length <= 6, formatter: (p) => fmtNum((p.data as number[])[2], 2), ...cellLabel(dark) },
        itemStyle: { borderColor: dark ? '#1b1b1f' : '#ffffff', borderWidth: 1 },
        emphasis: { itemStyle: { borderColor: dark ? '#fff' : '#18181b', borderWidth: 1.5 } },
      },
    ],
  }
}

export function perOriginOption(rows: Diagnostics['per_origin'], models: string[]): EChartsOption {
  const origins = Array.from(new Set(rows.map((r) => r.origin))).sort()
  const by = new Map(rows.map((r) => [`${r.model}|${r.origin}`, r.mase]))
  return {
    tooltip: { trigger: 'axis', valueFormatter: (v) => fmtMetric('mase', v) },
    legend: { top: 0, type: 'scroll' },
    grid: { left: 56, right: 16, top: 60, bottom: 42 },
    xAxis: { type: 'category', data: origins.map((o) => o.slice(0, 10)), name: t.results.origin, nameLocation: 'middle', nameGap: 26 },
    yAxis: { type: 'value', name: 'MASE', scale: true },
    series: models.map((m) => ({
      name: m,
      type: 'line',
      symbolSize: 5,
      itemStyle: { color: modelColor(m) },
      data: origins.map((o) => by.get(`${m}|${o}`) ?? null),
    })),
  }
}

// --------------------------------------------------------------------------- uncertainty

/** Where the actual falls: below P10 / inside P10-P90 / above P90. Nominal is 10 / 80 / 10. */
export function calibrationOption(rows: DiagCalibrationRow[], models: string[], dark = false): EChartsOption {
  const by = new Map(rows.map((r) => [r.model, r]))
  const ms = models.filter((m) => by.has(m))
  const parts = [
    { key: 'below_p10' as const, name: t.resultsX.belowP10, color: '#3F78E0' },
    { key: 'coverage' as const, name: t.resultsX.insideBand, color: '#9AA0A8' },
    { key: 'above_p90' as const, name: t.resultsX.aboveP90, color: '#F07D1A' },
  ]
  return {
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, valueFormatter: (v) => fmtMetric('coverage', v) },
    legend: { top: 0 },
    grid: { left: GRID_LEFT, right: 24, top: 56, bottom: 32 },
    yAxis: { type: 'category', data: ms, inverse: true, axisLabel: axisModel },
    xAxis: { type: 'value', min: 0, max: 1, axisLabel: { formatter: (v: number) => `${Math.round(v * 100)}%` } },
    series: parts.map((p, i) => ({
      name: p.name,
      type: 'bar',
      stack: 'cal',
      barWidth: '60%',
      itemStyle: { color: p.color },
      label: i === 1 ? { show: true, formatter: (q: { value: unknown }) => fmtMetric('coverage', q.value), fontSize: 10, color: '#18181b' } : undefined,
      data: ms.map((m) => by.get(m)![p.key]),
      markLine: i === 0 ? { symbol: 'none', silent: true, lineStyle: { type: 'dashed', color: dark ? '#f4f4f6' : '#18181b', opacity: 0.6 }, label: { formatter: '{b}', position: 'end' }, data: [{ name: '10 %', xAxis: 0.1 }, { name: '90 %', xAxis: 0.9 }] } : undefined,
    })),
  }
}

export function pinballOption(rows: DiagCalibrationRow[], models: string[]): EChartsOption {
  const by = new Map(rows.map((r) => [r.model, r]))
  const ms = models.filter((m) => by.has(m))
  const qs = [
    { key: 'pinball_p10' as const, name: 'P10', opacity: 0.45 },
    { key: 'pinball_p50' as const, name: 'P50', opacity: 1 },
    { key: 'pinball_p90' as const, name: 'P90', opacity: 0.7 },
  ]
  return {
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, valueFormatter: (v) => fmtNum(v as number, 1) },
    legend: { top: 0 },
    grid: { left: 60, right: 16, top: 56, bottom: 86 },
    xAxis: { type: 'category', data: ms, axisLabel: { rotate: 35, interval: 0 } },
    yAxis: { type: 'value', name: t.resultsX.pinballAxis },
    series: qs.map((q) => ({
      name: q.name,
      type: 'bar',
      itemStyle: { color: BASE_GREY, opacity: q.opacity },
      data: ms.map((m) => ({ value: by.get(m)![q.key], itemStyle: { color: modelColor(m), opacity: q.opacity } })),
    })),
  }
}

// --------------------------------------------------------------------------- robustness

function rankColors(n: number, dark: boolean): string[] {
  // rank 1 = strong orange ... last = pale neutral
  const a = [255, 121, 0]
  const b = dark ? [58, 58, 66] : [228, 228, 232]
  return Array.from({ length: n }, (_, i) => {
    const f = n === 1 ? 0 : i / (n - 1)
    const c = a.map((x, j) => Math.round(x + (b[j] - x) * f))
    return `rgb(${c[0]},${c[1]},${c[2]})`
  })
}

export function rankOption(ranks: Diagnostics['ranks'], models: string[], dark: boolean): EChartsOption {
  const by = new Map(ranks.rows.map((r) => [r.model, r]))
  const ms = models.filter((m) => by.has(m))
  const n = ranks.n_models ?? ranks.rows[0]?.counts.length ?? 0
  const colors = rankColors(n, dark)
  const total = ranks.n_units || 1
  return {
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, valueFormatter: (v) => fmtMetric('coverage', v) },
    legend: { top: 0, type: 'scroll' },
    grid: { left: GRID_LEFT, right: 60, top: 56, bottom: 32 },
    yAxis: { type: 'category', data: ms, inverse: true, axisLabel: axisModel },
    xAxis: { type: 'value', min: 0, max: 1, axisLabel: { formatter: (v: number) => `${Math.round(v * 100)}%` } },
    series: Array.from({ length: n }, (_, k) => ({
      name: fmt(t.resultsX.rankN, { n: k + 1 }),
      type: 'bar' as const,
      stack: 'rank',
      barWidth: '60%',
      itemStyle: { color: colors[k] },
      data: ms.map((m) => (by.get(m)!.counts[k] ?? 0) / total),
      label:
        k === n - 1
          ? { show: true, position: 'right' as const, formatter: (p: { dataIndex: number }) => `x̄ ${fmtNum(by.get(ms[p.dataIndex])!.mean_rank, 2)}`, fontSize: 10 }
          : undefined,
    })),
  }
}

export function winMatrixOption(w: Diagnostics['win_rate'], models: string[], dark: boolean): EChartsOption {
  const idx = models.map((m) => w.models.indexOf(m)).filter((i) => i >= 0)
  const ms = idx.map((i) => w.models[i])
  const data: [number, number, number | null][] = []
  idx.forEach((i, yi) => idx.forEach((j, xi) => data.push([xi, yi, i === j ? null : w.matrix[i][j]])))
  return {
    tooltip: {
      formatter: (p: unknown) => {
        const d = (p as { data: [number, number, number | null] }).data
        if (d[2] == null) return ''
        const pv = w.dm_pvalue[idx[d[1]]][idx[d[0]]]
        return `${fmt(t.resultsX.winTip, { a: ms[d[1]], b: ms[d[0]], p: fmtMetric('coverage', d[2]) })}<br/>DM p = ${fmtMetric('dm_pvalue', pv)}${pv != null && pv >= 0.05 ? ` (${t.resultsX.notSignificant})` : ''}`
      },
    },
    grid: { left: GRID_LEFT, right: 16, top: 8, bottom: 110 },
    xAxis: { type: 'category', data: ms, axisLabel: { rotate: 40, interval: 0, width: 100, overflow: 'truncate' }, axisTick: { show: false }, name: t.resultsX.opponent, nameLocation: 'end' },
    yAxis: { type: 'category', data: ms, inverse: true, axisLabel: axisModel, axisTick: { show: false } },
    visualMap: { min: 0, max: 1, show: false, inRange: { color: divColors(dark) } },
    series: [
      {
        type: 'heatmap',
        data,
        label: {
          show: ms.length <= 12,
          formatter: (p) => {
            const d = p.data as [number, number, number | null]
            if (d[2] == null) return ''
            const pv = w.dm_pvalue[idx[d[1]]][idx[d[0]]]
            return `${Math.round(d[2] * 100)}${pv != null && pv < 0.05 ? '*' : ''}`
          },
          ...cellLabel(dark),
        },
        itemStyle: { borderColor: dark ? '#1b1b1f' : '#ffffff', borderWidth: 1 },
      },
    ],
  }
}

// --------------------------------------------------------------------------- bias

export function biasBarOption(rows: Diagnostics['bias']['summary'], models: string[]): EChartsOption {
  const by = new Map(rows.map((r) => [r.model, r]))
  const ms = models.filter((m) => by.has(m))
  return {
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, valueFormatter: (v) => `${fmtNum(v as number, 2)} %` },
    grid: { left: GRID_LEFT, right: 56, top: 12, bottom: 36 },
    yAxis: { type: 'category', data: ms, inverse: true, axisLabel: axisModel },
    xAxis: { type: 'value', name: t.resultsX.biasAxis, nameLocation: 'middle', nameGap: 24 },
    series: [
      {
        type: 'bar',
        data: ms.map((m) => ({ value: by.get(m)!.bias_pct, itemStyle: { color: modelColor(m) } })),
        label: { show: true, position: 'right', formatter: (p) => `${fmtNum(p.value as number, 1)} %`, fontSize: 10 },
        markLine: dashed(0, 'x', '0'),
      },
    ],
  }
}

export function residualOption(bins: Diagnostics['bias']['by_actual'], models: string[], pct: boolean): EChartsOption {
  return {
    tooltip: { trigger: 'axis', valueFormatter: (v) => (pct ? `${fmtNum(v as number, 1)} %` : fmtNum(v as number, 1)) },
    legend: { top: 0, type: 'scroll' },
    grid: { left: 60, right: 16, top: 60, bottom: 44 },
    xAxis: { type: 'category', data: bins.map((b) => fmtNum(b.mean_actual, 0)), name: t.resultsX.actualBin, nameLocation: 'middle', nameGap: 26 },
    yAxis: { type: 'value', name: pct ? t.resultsX.residualPct : t.resultsX.residual, scale: true },
    series: models.map((m, i) => ({
      name: m,
      type: 'line',
      symbolSize: 5,
      itemStyle: { color: modelColor(m) },
      data: bins.map((b) => (pct ? b.mean_error_pct[m] : b.mean_error[m]) ?? null),
      markLine: i === 0 ? dashed(0, 'y', '0') : undefined,
    })),
  }
}
