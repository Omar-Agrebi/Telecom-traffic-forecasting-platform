import type { EChartsOption } from 'echarts'
import type { Scope } from './vizApi'
import { t } from '@/i18n'
import { fmtNum } from '@/lib/format'

export const PERIOD_COLORS: Record<string, string> = {
  normal: '#5C6370',
  ramadan: '#8E44AD',
  summer: '#E0A800',
  school_break: '#2463C9',
  holiday: '#D92D20',
  eid: '#1A8F4C',
  normal_weekday: '#0E9AA7',
  normal_weekend: '#C2185B',
}

export const HEAT_COLORS = ['#fff7ef', '#ffc48a', '#FF7900', '#a14300']

export function scopeKey(s: Scope): string {
  return s.cell_id ? `cell:${s.cell_id}` : s.area_type ? `area:${s.area_type}` : 'all'
}

export function parseScope(v: string): Scope {
  if (v.startsWith('cell:')) return { cell_id: v.slice(5) }
  if (v.startsWith('area:')) return { area_type: v.slice(5) }
  return {}
}

/** Hour x weekday heatmap option. The colour scale sits below the axis with enough room so labels never overlap. */
export function weekdayHeatmapOption(weekdays: string[], hours: number[], matrix: (number | null)[][], unit: string): EChartsOption {
  const data: [number, number, number | null][] = []
  let max = 0
  matrix.forEach((row, d) =>
    row.forEach((v, hr) => {
      data.push([hr, d, v])
      if (v != null && v > max) max = v
    }),
  )
  return {
    tooltip: {
      position: 'top',
      formatter: (p: unknown) => {
        const v = (p as { data: [number, number, number | null] }).data
        return `${weekdays[v[1]]} ${String(v[0]).padStart(2, '0')}:00<br/><b>${fmtNum(v[2])}</b> ${unit}`
      },
    },
    grid: { left: 52, right: 16, top: 8, bottom: 96 },
    xAxis: { type: 'category', data: hours.map(String), splitArea: { show: true }, name: t.data.hour, nameLocation: 'middle', nameGap: 28 },
    yAxis: { type: 'category', data: weekdays.map((w) => w.slice(0, 3)), inverse: true },
    visualMap: {
      min: 0,
      max: max || 1,
      calculable: true,
      orient: 'horizontal',
      left: 'center',
      bottom: 6,
      itemWidth: 14,
      itemHeight: 220,
      precision: 0,
      inRange: { color: HEAT_COLORS },
    },
    series: [{ type: 'heatmap', data, emphasis: { itemStyle: { borderColor: '#333', borderWidth: 1 } } }],
  }
}
