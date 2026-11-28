import { useMemo, useState } from 'react'
import type { EChartsOption } from 'echarts'
import type { Cell } from '@/api/types'
import { Chart } from '@/components/Chart'
import { ChartSkeleton, ErrorState } from '@/components/States'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Select } from '@/components/ui/select'
import { fmt, t } from '@/i18n'
import { fmtInt, fmtNum } from '@/lib/format'
import { ScopePicker } from './viz'
import { PERIOD_COLORS } from './vizUtils'
import { useVizPeriods, useVizWeather, type PeriodProfilesViz, type Scope, type WeatherData } from './vizApi'

type Mode = 'abs' | 'share'

function groupName(k: string): string {
  return t.dataX.groupName[k] ?? t.periodName[k] ?? k
}

function periodsOption(p: PeriodProfilesViz, mode: Mode): EChartsOption {
  const keys = Object.keys(p.profiles)
  const sel: Record<string, boolean> = {}
  keys.forEach((k) => (sel[groupName(k)] = k !== 'normal_weekday' && k !== 'normal_weekend'))
  return {
    tooltip: { trigger: 'axis', valueFormatter: (v) => (mode === 'share' ? `${fmtNum(v as number, 2)} %` : fmtNum(v as number, 0)) },
    legend: { top: 0, type: 'scroll', selected: sel },
    grid: { left: 64, right: 16, top: 40, bottom: 44 },
    xAxis: { type: 'category', data: p.hours.map(String), name: t.data.hour, nameLocation: 'middle', nameGap: 26 },
    yAxis: { type: 'value', name: mode === 'share' ? t.dataX.shareOfDay : p.target, nameGap: 12 },
    series: keys.map((k) => {
      const prof = p.profiles[k]
      const tot = prof.mean.reduce<number>((a, v) => a + (v ?? 0), 0) || 1
      return {
        name: groupName(k),
        type: 'line' as const,
        smooth: true,
        showSymbol: false,
        data: prof.mean.map((v) => (v == null ? null : mode === 'share' ? (v / tot) * 100 : v)),
        lineStyle: { width: k === 'normal' || k === 'ramadan' ? 2.8 : 1.8, type: k === 'normal_weekday' || k === 'normal_weekend' ? ('dashed' as const) : ('solid' as const) },
        itemStyle: { color: PERIOD_COLORS[k] ?? '#888' },
      }
    }),
  }
}

function tempOption(w: WeatherData): EChartsOption {
  const bins = w.temperature
  const ratios = [...bins.map((b) => b.ratio), ...bins.map((b) => b.ratio_afternoon)].filter((v): v is number => v != null)
  return {
    tooltip: {
      trigger: 'axis',
      formatter: (ps: unknown) => {
        const arr = ps as { dataIndex: number }[]
        const b = bins[arr[0].dataIndex]
        return `<b>${b.lo}–${b.hi} °C</b> (${fmtInt(b.n)} ${t.dataX.hourSlots})<br/>${t.dataX.relTraffic}: ${fmtNum(b.ratio, 3)}<br/>${t.dataX.afternoon}: ${fmtNum(b.ratio_afternoon, 3)}`
      },
    },
    legend: { top: 0 },
    grid: { left: 56, right: 16, top: 40, bottom: 44 },
    xAxis: { type: 'category', data: bins.map((b) => `${b.lo}–${b.hi}`), name: '°C', nameLocation: 'middle', nameGap: 26 },
    yAxis: { type: 'value', scale: true, min: Math.max(0, Math.floor(Math.min(...ratios, 1) * 20) / 20 - 0.02), name: t.dataX.relTraffic, nameGap: 12 },
    series: [
      {
        name: t.dataX.allHours,
        type: 'bar',
        data: bins.map((b) => b.ratio),
        itemStyle: { color: '#FF7900' },
        markLine: { silent: true, symbol: 'none', lineStyle: { color: '#888', type: 'dashed' }, data: [{ yAxis: 1 }], label: { show: false } },
      },
      { name: t.dataX.afternoon, type: 'line', connectNulls: true, symbolSize: 6, itemStyle: { color: '#2463C9' }, data: bins.map((b) => b.ratio_afternoon) },
    ],
  }
}

function rainOption(w: WeatherData): EChartsOption {
  const vals = w.rain.map((r) => r.ratio).filter((v): v is number => v != null)
  return {
    tooltip: {
      trigger: 'axis',
      formatter: (ps: unknown) => {
        const r = w.rain[(ps as { dataIndex: number }[])[0].dataIndex]
        return `<b>${r.label}</b> (${fmtInt(r.n)} ${t.dataX.hourSlots})<br/>${t.dataX.relTraffic}: ${fmtNum(r.ratio, 3)}`
      },
    },
    grid: { left: 56, right: 16, top: 24, bottom: 44 },
    xAxis: { type: 'category', data: w.rain.map((r) => r.label), name: t.dataX.rainfall, nameLocation: 'middle', nameGap: 26 },
    yAxis: { type: 'value', scale: true, min: Math.max(0, Math.floor(Math.min(...vals, 1) * 50) / 50 - 0.02), name: t.dataX.relTraffic, nameGap: 12 },
    series: [
      {
        type: 'bar',
        data: w.rain.map((r) => ({ value: r.ratio, itemStyle: { color: r.label === 'dry' ? '#5C6370' : '#2463C9' } })),
        markLine: { silent: true, symbol: 'none', lineStyle: { color: '#888', type: 'dashed' }, data: [{ yAxis: 1 }], label: { show: false } },
      },
    ],
  }
}

export function EffectsPanel({ datasetId, cells }: { datasetId: string; cells: Cell[] }) {
  const [scope, setScope] = useState<Scope>({})
  const [mode, setMode] = useState<Mode>('abs')
  const periods = useVizPeriods(datasetId, scope)
  const weather = useVizWeather(datasetId, scope)
  const pOpt = useMemo(() => (periods.data ? periodsOption(periods.data, mode) : null), [periods.data, mode])
  const tOpt = useMemo(() => (weather.data?.temperature.length ? tempOption(weather.data) : null), [weather.data])
  const rOpt = useMemo(() => (weather.data?.rain.length ? rainOption(weather.data) : null), [weather.data])

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm text-muted-foreground">{t.dataX.scope}</span>
        <ScopePicker cells={cells} value={scope} onChange={setScope} />
      </div>
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-end justify-between gap-2">
            <div>
              <CardTitle>{t.dataX.periodsTitle}</CardTitle>
              <CardDescription>{t.dataX.periodsHint}</CardDescription>
            </div>
            <Select
              className="w-56"
              aria-label={t.dataX.valueMode}
              value={mode}
              onValueChange={(v) => setMode(v as Mode)}
              options={[
                { value: 'abs', label: t.dataX.modeAbs },
                { value: 'share', label: t.dataX.modeShare },
              ]}
            />
          </div>
        </CardHeader>
        <CardContent>
          {periods.error ? <ErrorState error={periods.error} onRetry={() => periods.refetch()} /> : pOpt ? <Chart option={pOpt} height={340} /> : <ChartSkeleton height={340} />}
          {periods.data && (
            <p className="mt-1 text-xs text-muted-foreground">
              {Object.entries(periods.data.profiles)
                .filter(([k]) => !k.startsWith('normal_'))
                .map(([k, v]) => `${groupName(k)}: ${fmtInt(v.daily_mean)}`)
                .join(' · ')}{' '}
              ({t.dataX.dailyMeanNote})
            </p>
          )}
        </CardContent>
      </Card>
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>{t.dataX.tempTitle}</CardTitle>
            <CardDescription>{t.dataX.weatherHint}</CardDescription>
          </CardHeader>
          <CardContent>
            {weather.error ? <ErrorState error={weather.error} onRetry={() => weather.refetch()} /> : tOpt ? <Chart option={tOpt} height={300} /> : <ChartSkeleton height={300} />}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>{t.dataX.rainTitle}</CardTitle>
            <CardDescription>{weather.data ? fmt(t.dataX.rainHint, { u: weather.data.unit }) : t.dataX.weatherHint}</CardDescription>
          </CardHeader>
          <CardContent>{rOpt ? <Chart option={rOpt} height={300} /> : <ChartSkeleton height={300} />}</CardContent>
        </Card>
      </div>
    </div>
  )
}
