import { useMemo } from 'react'
import type { EChartsOption } from 'echarts'
import { Chart } from '@/components/Chart'
import { t, fmt } from '@/i18n'
import { probExceed } from '@/lib/alerts'
import { fmtPct } from '@/lib/format'
import type { ForecastPoint } from '@/api/types'

export type RiskMetric = 'prob' | 'p90'

const short = (ds: string) => ds.replace('T', ' ').slice(5, 16)

/**
 * Cells (rows, sorted by risk) x future steps (columns) heatmap of P(load > threshold) or of the P90 load.
 * Recomputed client-side from P10/P50/P90 so it follows the threshold slider.
 */
export function RiskHeatmap({
  points,
  cells,
  thr,
  metric,
  selected,
  onSelect,
}: {
  points: ForecastPoint[]
  cells: string[] // already sorted, highest risk first
  thr: number
  metric: RiskMetric
  selected?: string
  onSelect: (cell: string) => void
}) {
  const { option, height } = useMemo(() => {
    const rowIdx = new Map(cells.map((c, i) => [c, cells.length - 1 - i])) // highest risk at the top
    const steps = Array.from(new Set(points.map((p) => p.ds))).sort()
    const colIdx = new Map(steps.map((d, i) => [d, i]))
    const data: [number, number, number][] = []
    let maxV = metric === 'prob' ? 1 : 0
    for (const p of points) {
      const y = rowIdx.get(p.unique_id)
      const x = colIdx.get(p.ds)
      if (y == null || x == null) continue
      const l10 = p.load_p10 ?? NaN
      const l50 = p.load_p50 ?? NaN
      const l90 = p.load_p90 ?? NaN
      if (!Number.isFinite(l90)) continue
      const v = metric === 'prob' ? (Number.isFinite(l10) && Number.isFinite(l50) ? probExceed(l10, l50, l90, thr) : l90 > thr ? 1 : 0) : l90
      if (metric === 'p90') maxV = Math.max(maxV, v)
      data.push([x, y, v])
    }
    const name = metric === 'prob' ? t.ux.probExceedAt : t.forecast.peakP90
    const opt: EChartsOption = {
      grid: { left: 96, right: 24, top: 8, bottom: 62 },
      tooltip: {
        position: 'top',
        formatter: (p: unknown) => {
          const [x, y, v] = (p as { value: [number, number, number] }).value
          return `<b>${cells[cells.length - 1 - y]}</b><br/>${short(steps[x])}<br/>${name}: <b>${fmtPct(v, 1)}</b>`
        },
      },
      xAxis: {
        type: 'category',
        data: steps.map(short),
        splitArea: { show: false },
        axisLabel: { interval: Math.max(0, Math.ceil(steps.length / 12) - 1), fontSize: 10 },
      },
      yAxis: {
        type: 'category',
        data: cells.slice().reverse(),
        axisLabel: { fontSize: 10, formatter: (v: string) => (v === selected ? `▶ ${v}` : v) },
      },
      visualMap: {
        min: 0,
        max: metric === 'prob' ? 1 : Math.max(maxV, thr, 0.01),
        calculable: false,
        orient: 'horizontal',
        left: 'center',
        bottom: 0,
        itemWidth: 12,
        itemHeight: 160,
        text: [metric === 'prob' ? '100 %' : fmtPct(Math.max(maxV, thr), 0), '0'],
        textStyle: { fontSize: 11 },
        inRange: { color: ['#1A8F4C', '#E7C421', '#FF7900', '#D92D20'] },
      },
      series: [
        {
          type: 'heatmap',
          data,
          progressive: 0,
          emphasis: { itemStyle: { borderColor: '#18181b', borderWidth: 1 } },
          itemStyle: { borderColor: 'rgba(127,127,127,0.15)', borderWidth: 0.5 },
        },
      ],
    }
    return { option: opt, height: Math.min(900, Math.max(180, cells.length * 16 + 90)) }
  }, [points, cells, thr, metric, selected])

  return (
    <div role="img" aria-label={fmt(t.ux.heatmapAria, { n: cells.length })}>
      <Chart option={option} height={height} onClick={(p) => {
        const v = (p.value as number[] | undefined)?.[1]
        if (v != null) onSelect(cells[cells.length - 1 - v])
      }} />
    </div>
  )
}
