import { useMemo } from 'react'
import type { EChartsOption } from 'echarts'
import { Chart } from '@/components/Chart'
import { fmt, t } from '@/i18n'
import { fmtDate, fmtNum, parseTs } from '@/lib/format'
import type { CapCellDetail } from './api'
import { fmtMonths } from './utils'

const pct = (v: number) => `${fmtNum(v * 100, 1)} %`

/** History + projection fan (P10-P90) + threshold line for one cell; optional scenario median. */
export function FanChart({ d, scenario, horizon, height = 340 }: { d: CapCellDetail; scenario?: CapCellDetail; horizon: number; height?: number }) {
  const option = useMemo<EChartsOption>(() => {
    const hx = d.history.week.map(parseTs)
    const px = d.projection.week.map(parseTs)
    const zip = (xs: number[], ys: (number | null)[]) => xs.map((x, i) => [x, ys[i]])
    // fan: transparent lower line + stacked (p90 - p10) area
    const lower = zip(px, d.projection.p10)
    const width = zip(
      px,
      d.projection.p90.map((v, i) => v - d.projection.p10[i]),
    )
    const lastHist = hx[hx.length - 1]
    const crossLines: { xAxis: number; name: string; lineStyle?: object; label?: object }[] = [
      { xAxis: lastHist, name: t.capacity.now, label: { formatter: t.capacity.now, position: 'insideEndTop' }, lineStyle: { color: '#9d9da6', type: 'dotted' } },
    ]
    if (d.months_to_threshold != null && d.months_to_threshold > 0) {
      const k = d.projection.p50.findIndex((v) => v >= d.threshold)
      if (k >= 0)
        crossLines.push({
          xAxis: px[k],
          name: 'cross',
          label: { formatter: fmt(t.capacity.crossing, { v: fmtMonths(d.months_to_threshold, horizon) }), position: 'insideEndTop' },
          lineStyle: { color: '#D92D20', type: 'dashed' },
        })
    }
    const maxY = Math.max(d.threshold * 1.15, ...d.projection.p90, ...d.history.p95_load, ...(scenario?.projection.p50 ?? []))
    const series: EChartsOption['series'] = [
      {
        name: t.capacity.observed,
        type: 'line',
        data: zip(hx, d.history.p95_load),
        showSymbol: true,
        symbolSize: 4,
        lineStyle: { width: 1.4, color: '#2463C9' },
        itemStyle: { color: '#2463C9' },
        markLine: {
          silent: true,
          symbol: 'none',
          data: [
            { yAxis: d.threshold, name: t.capacity.thresholdLine, label: { formatter: `${t.capacity.thresholdLine} ${pct(d.threshold)}`, position: 'insideStartTop' }, lineStyle: { color: '#D92D20', type: 'solid', width: 1.5 } },
            ...crossLines,
          ],
        },
      },
      { name: t.capacity.adjusted, type: 'line', data: zip(hx, d.history.adjusted), showSymbol: false, lineStyle: { width: 1, color: '#9d9da6', type: 'dotted' }, itemStyle: { color: '#9d9da6' } },
      { name: t.capacity.fitted, type: 'line', data: zip(hx, d.history.fitted), showSymbol: false, lineStyle: { width: 1.6, color: '#FF7900', type: 'dashed' }, itemStyle: { color: '#FF7900' } },
      { name: 'p10', type: 'line', data: lower, stack: 'fan', showSymbol: false, lineStyle: { opacity: 0 }, silent: true, tooltip: { show: false } },
      { name: t.capacity.band, type: 'line', data: width, stack: 'fan', showSymbol: false, lineStyle: { opacity: 0 }, areaStyle: { color: '#FF7900', opacity: 0.18 }, itemStyle: { color: '#FFB066' }, silent: true },
      { name: t.capacity.p50, type: 'line', data: zip(px, d.projection.p50), showSymbol: false, lineStyle: { width: 2.2, color: '#FF7900' }, itemStyle: { color: '#FF7900' } },
    ]
    if (scenario)
      series.push({ name: t.capacity.scenarioLine, type: 'line', data: zip(px, scenario.projection.p50), showSymbol: false, lineStyle: { width: 2, color: '#8E44AD', type: 'dashed' }, itemStyle: { color: '#8E44AD' } })
    return {
      grid: { left: 52, right: 20, top: 52, bottom: 52 },
      legend: { top: 0, type: 'scroll', data: [t.capacity.observed, t.capacity.fitted, t.capacity.p50, t.capacity.band, ...(scenario ? [t.capacity.scenarioLine] : []), t.capacity.adjusted], textStyle: { fontSize: 11 } },
      tooltip: {
        trigger: 'axis',
        formatter: (ps: unknown) => {
          const arr = ps as { axisValue: number; seriesName: string; value: [number, number]; dataIndex: number; marker: string }[]
          if (!arr.length) return ''
          const lines = [`<b>${fmtDate(arr[0].axisValue)}</b>`]
          for (const p of arr) {
            if (p.seriesName === 'p10') continue
            if (p.seriesName === t.capacity.band) {
              const i = p.dataIndex
              lines.push(`${p.marker}${p.seriesName}: ${pct(d.projection.p10[i])} – ${pct(d.projection.p90[i])}`)
            } else if (p.value?.[1] != null) lines.push(`${p.marker}${p.seriesName}: ${pct(p.value[1])}`)
          }
          return lines.join('<br/>')
        },
      },
      xAxis: { type: 'time' },
      yAxis: { type: 'value', min: 0, max: Math.ceil(maxY * 20) / 20, axisLabel: { formatter: (v: number) => `${Math.round(v * 100)}%` } },
      dataZoom: [{ type: 'inside' }, { type: 'slider', height: 16, bottom: 6 }],
      series,
    }
  }, [d, scenario, horizon])
  return <Chart option={option} height={height} />
}
