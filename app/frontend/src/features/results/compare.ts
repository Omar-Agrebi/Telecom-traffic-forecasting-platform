import type { EChartsOption } from 'echarts'
import type { Leaderboard, LeaderboardRow, Experiment } from '@/api/types'
import { fmt, t } from '@/i18n'
import { colorFor } from '@/lib/chart'
import { fmtMetric, lowerIsBetter } from '@/lib/metrics'

export interface CompareItem {
  e: Experiment
  lb: Leaderboard
}

export const val = (r: LeaderboardRow | undefined, metric: string): number | null => {
  const v = r ? (r as unknown as Record<string, unknown>)[metric] : null
  return typeof v === 'number' && Number.isFinite(v) ? v : null
}

/** Signed "goodness" of a value: higher = better, for any metric direction. */
export function goodness(metric: string, v: number): number {
  const lib = lowerIsBetter(metric)
  if (lib === null) return -Math.abs(v - 0.8)
  return lib ? -v : v
}

export function rowsOf(lb: Leaderboard): Map<string, LeaderboardRow> {
  return new Map(lb.rows.filter((r) => r.status === 'done').map((r) => [r.model, r]))
}

export function compareModels(items: CompareItem[], metric: string, refIdx: number): string[] {
  const all = Array.from(new Set(items.flatMap((x) => [...rowsOf(x.lb).keys()])))
  const ref = rowsOf(items[refIdx].lb)
  return all.sort((a, b) => {
    const va = val(ref.get(a), metric)
    const vb = val(ref.get(b), metric)
    if (va == null && vb == null) return a.localeCompare(b)
    if (va == null) return 1
    if (vb == null) return -1
    return goodness(metric, vb) - goodness(metric, va)
  })
}

export function deltaChartOption(items: CompareItem[], metric: string, refIdx: number): EChartsOption {
  const maps = items.map((x) => rowsOf(x.lb))
  const models = compareModels(items, metric, refIdx).filter((m) => val(maps[refIdx].get(m), metric) != null)
  const others = items.map((_, i) => i).filter((i) => i !== refIdx)
  const label = t.metrics[metric] ?? metric
  return {
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, valueFormatter: (v) => (typeof v === 'number' ? `${v > 0 ? '+' : ''}${fmtMetric(metric, v)}` : '—') },
    legend: { top: 0, type: 'scroll' },
    grid: { left: 132, right: 40, top: 36, bottom: 36 },
    yAxis: { type: 'category', data: models, inverse: true, axisLabel: { width: 122, overflow: 'truncate' } },
    xAxis: { type: 'value', name: fmt(t.resultsX.compare.deltaAxis, { metric: label }), nameLocation: 'middle', nameGap: 24 },
    series: others.map((i) => ({
      name: items[i].e.name,
      type: 'bar' as const,
      itemStyle: { color: colorFor(i) },
      data: models.map((m) => {
        const a = val(maps[i].get(m), metric)
        const b = val(maps[refIdx].get(m), metric)
        return a != null && b != null ? a - b : null
      }),
      markLine: i === others[0] ? { symbol: 'none', silent: true, lineStyle: { type: 'dashed' as const, color: '#8B9099' }, label: { show: false }, data: [{ xAxis: 0 }] } : undefined,
    })),
  }
}
