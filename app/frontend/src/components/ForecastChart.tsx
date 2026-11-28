import { useMemo } from 'react'
import type { EChartsOption, SeriesOption } from 'echarts'
import { Chart } from '@/components/Chart'
import { t } from '@/i18n'
import { BASELINE_COLOR, colorFor, lineDefaults } from '@/lib/chart'
import { fmtNum, fmtTs, parseTs } from '@/lib/format'

export interface BandSeries {
  name: string
  ds: string[]
  p10: (number | null)[]
  p50: (number | null)[]
  p90: (number | null)[]
  color?: string
}

/**
 * History + actuals line, P50 line per model and a P10-P90 band (stacked areas).
 * Optional vertical origin marker and horizontal threshold line.
 */
export function ForecastChart({
  actual,
  models,
  origin,
  threshold,
  yName,
  height = 360,
  valueFormatter = (v: number) => fmtNum(v),
}: {
  actual?: { timestamp: string[]; y: (number | null)[] }
  models: BandSeries[]
  origin?: string
  threshold?: { value: number; label: string }
  yName?: string
  height?: number
  valueFormatter?: (v: number) => string
}) {
  const option = useMemo<EChartsOption>(() => {
    const series: SeriesOption[] = []
    if (actual) {
      const data = actual.timestamp.map((ts, i) => [parseTs(ts), actual.y[i]])
      series.push({
        name: t.results.actual,
        type: 'line',
        data,
        showSymbol: false,
        lineStyle: { width: 1.4, color: '#18181b' },
        itemStyle: { color: '#3f3f46' },
        z: 5,
        ...lineDefaults(data.length),
        markLine: origin
          ? { symbol: 'none', silent: true, label: { formatter: t.results.origin, position: 'insideEndTop' }, lineStyle: { type: 'dashed', color: BASELINE_COLOR }, data: [{ xAxis: parseTs(origin) }] }
          : undefined,
      })
    }
    models.forEach((m, i) => {
      const color = m.color ?? colorFor(i)
      const x = m.ds.map(parseTs)
      const stack = `band-${m.name}`
      series.push({
        name: m.name,
        type: 'line',
        stack,
        color, // the legend takes its colour from the first series with this name
        data: x.map((tt, j) => [tt, m.p10[j]]),
        showSymbol: false,
        lineStyle: { opacity: 0 },
        areaStyle: { opacity: 0 },
        tooltip: { show: false },
        silent: true,
      } as SeriesOption)
      series.push({
        name: m.name,
        type: 'line',
        stack,
        color,
        data: x.map((tt, j) => [tt, m.p90[j] != null && m.p10[j] != null ? (m.p90[j] as number) - (m.p10[j] as number) : null]),
        showSymbol: false,
        lineStyle: { opacity: 0 },
        areaStyle: { color, opacity: 0.16 },
        tooltip: { show: false },
        silent: true,
      } as SeriesOption)
      series.push({
        name: m.name,
        type: 'line',
        data: x.map((tt, j) => [tt, m.p50[j]]),
        showSymbol: false,
        color,
        lineStyle: { width: 2, color },
        itemStyle: { color },
        z: 4,
      })
    })
    if (threshold) {
      series.push({
        name: threshold.label,
        type: 'line',
        data: [],
        markLine: {
          symbol: 'none',
          silent: true,
          lineStyle: { color: '#D92D20', type: 'dashed', width: 1.5 },
          label: { formatter: threshold.label, position: 'insideEndTop', color: '#D92D20' },
          data: [{ yAxis: threshold.value }],
        },
      })
    }
    // tooltip: P50 with its band
    const bandOf = new Map(models.map((m) => [m.name, m]))
    return {
      legend: { top: 0, type: 'scroll', data: [...(actual ? [t.results.actual] : []), ...models.map((m) => m.name)] },
      grid: { left: 64, right: 24, top: 36, bottom: 64 },
      tooltip: {
        trigger: 'axis',
        formatter: (ps: unknown) => {
          const arr = ps as { seriesName: string; value: [number, number | null]; color: string; seriesIndex: number }[]
          if (!arr.length) return ''
          const tt = arr[0].value[0]
          const lines = [`<b>${fmtTs(tt)}</b>`]
          for (const p of arr) {
            const v = p.value[1]
            const m = bandOf.get(p.seriesName)
            let extra = ''
            if (m) {
              const j = m.ds.findIndex((d) => parseTs(d) === tt)
              if (j >= 0 && m.p10[j] != null && m.p90[j] != null) extra = ` <span style="opacity:.7">[${valueFormatter(m.p10[j] as number)} – ${valueFormatter(m.p90[j] as number)}]</span>`
            }
            lines.push(`<span style="color:${p.color}">●</span> ${p.seriesName}: <b>${v == null ? '—' : valueFormatter(v)}</b>${extra}`)
          }
          return lines.join('<br/>')
        },
      },
      xAxis: { type: 'time' },
      yAxis: { type: 'value', name: yName, scale: false, axisLabel: { formatter: (v: number) => valueFormatter(v) } },
      dataZoom: [{ type: 'inside' }, { type: 'slider', height: 20, bottom: 8 }],
      series,
    }
  }, [actual, models, origin, threshold, yName, valueFormatter])
  return <Chart option={option} height={height} />
}
