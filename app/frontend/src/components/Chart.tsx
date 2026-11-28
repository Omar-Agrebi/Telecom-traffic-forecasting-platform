import { useEffect, useRef } from 'react'
import * as echarts from 'echarts/core'
import { BarChart, BoxplotChart, HeatmapChart, LineChart, ScatterChart } from 'echarts/charts'
import {
  CalendarComponent,
  DataZoomComponent,
  GridComponent,
  LegendComponent,
  MarkAreaComponent,
  MarkLineComponent,
  TooltipComponent,
  VisualMapComponent,
} from 'echarts/components'
import { LabelLayout } from 'echarts/features'
import { CanvasRenderer } from 'echarts/renderers'
import type { EChartsOption, ECharts, ECElementEvent } from 'echarts'
import { cn } from '@/lib/utils'
import { useTheme } from '@/hooks/useTheme'
import { PALETTE } from '@/lib/chart'

echarts.use([
  BarChart,
  BoxplotChart,
  HeatmapChart,
  LineChart,
  ScatterChart,
  CalendarComponent,
  DataZoomComponent,
  GridComponent,
  LegendComponent,
  MarkAreaComponent,
  MarkLineComponent,
  TooltipComponent,
  VisualMapComponent,
  LabelLayout,
  CanvasRenderer,
])


interface Props {
  option: EChartsOption
  height?: number | string
  className?: string
  onClick?: (p: ECElementEvent) => void
  loading?: boolean
}

/**
 * Thin ECharts wrapper: one instance per mount, resized with the container.
 * Runs with useUTC: data timestamps are naive local Tunisia time parsed as UTC (lib/format.ts),
 * so the browser time zone never shifts them.
 */
export function Chart({ option, height = 320, className, onClick, loading }: Props) {
  const ref = useRef<HTMLDivElement>(null)
  const chart = useRef<ECharts | null>(null)
  const clickRef = useRef(onClick)
  const { dark } = useTheme()

  useEffect(() => {
    clickRef.current = onClick
  }, [onClick])

  useEffect(() => {
    if (!ref.current) return
    const c = echarts.init(ref.current, dark ? 'dark' : undefined, { renderer: 'canvas' })
    chart.current = c
    c.on('click', (p) => clickRef.current?.(p as ECElementEvent))
    const ro = new ResizeObserver(() => c.resize())
    ro.observe(ref.current)
    return () => {
      ro.disconnect()
      c.dispose()
      chart.current = null
    }
  }, [dark])

  useEffect(() => {
    const c = chart.current
    if (!c) return
    const textColor = dark ? '#c9c9d0' : '#3f3f46'
    const base: EChartsOption = {
      useUTC: true,
      color: PALETTE,
      backgroundColor: 'transparent',
      textStyle: { fontFamily: 'Inter, ui-sans-serif, system-ui, sans-serif', color: textColor },
      animation: false,
      grid: { left: 56, right: 24, top: 36, bottom: 40, containLabel: false },
    }
    c.setOption({ ...base, ...option } as EChartsOption, { notMerge: true })
  }, [option, dark])

  useEffect(() => {
    const c = chart.current
    if (!c) return
    if (loading) c.showLoading('default', { text: '', color: '#FF7900', maskColor: 'rgba(127,127,127,0.08)' })
    else c.hideLoading()
  }, [loading, dark])

  return <div ref={ref} className={cn('w-full min-w-0', className)} style={{ height }} />
}
