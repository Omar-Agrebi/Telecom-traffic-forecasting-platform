import { useMemo, useState } from 'react'
import type { EChartsOption } from 'echarts'
import { useGroundTruth, usePeriodProfiles, useSeries, useWeekdayProfile } from '@/api/hooks'
import type { Cell, Dataset } from '@/api/types'
import { Chart } from '@/components/Chart'
import { ChartSkeleton, Empty, ErrorState } from '@/components/States'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Field, Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { Switch } from '@/components/ui/checkbox'
import { Stat } from '@/components/ui/misc'
import { fmt, label, t } from '@/i18n'
import { AREA_COLORS, colorFor, lineDefaults } from '@/lib/chart'
import { addDays, fmtDate, fmtNum, fmtPct, parseTs } from '@/lib/format'
import { categoricalRuns, markAreaData, rangesToRuns } from '@/lib/overlays'

const PERIOD_ORDER = ['normal', 'ramadan', 'summer', 'school_break']
const PERIOD_COLORS: Record<string, string> = { normal: '#5C6370', ramadan: '#8E44AD', summer: '#E0A800', school_break: '#2463C9' }

type RangeKey = '2w' | '8w' | 'full' | 'ramadan' | 'custom'

export function CellExplorer({ dataset, cell, cellIds, onCellChange }: { dataset: Dataset; cell: Cell; cellIds: string[]; onCellChange: (id: string) => void }) {
  const end = fmtDate(dataset.end)
  const start = fmtDate(dataset.start)
  const numeric = dataset.numeric_columns.length ? dataset.numeric_columns : ['traffic_mb']
  const target = dataset.default_target ?? numeric[0]
  const [column, setColumn] = useState(target)
  const [rangeKey, setRangeKey] = useState<RangeKey>('8w')
  const [custom, setCustom] = useState({ from: addDays(end, -56), to: end })
  const [freq, setFreq] = useState<string>('')
  const [scopeAll, setScopeAll] = useState(false)
  const [heatPeriod, setHeatPeriod] = useState('')

  const range = useMemo(() => {
    switch (rangeKey) {
      case '2w':
        return { from: addDays(end, -14), to: end }
      case '8w':
        return { from: addDays(end, -56), to: end }
      case 'ramadan':
        return { from: '2026-02-11', to: '2026-03-26' }
      case 'full':
        return { from: start, to: end }
      default:
        return custom
    }
  }, [rangeKey, custom, start, end])

  const cats = dataset.categorical_columns.filter((c) => ['period', 'special_day', 'local_event'].includes(c))
  const series = useSeries({
    datasetId: dataset.id,
    cellIds: [cell.cell_id],
    start: range.from,
    end: `${range.to}T23:59:59`,
    freq: freq || undefined,
    columns: [column, ...cats],
  })
  const gt = useGroundTruth(dataset.id, cell.cell_id, !!dataset.has_ground_truth)
  const profiles = usePeriodProfiles(dataset.id, scopeAll ? undefined : cell.cell_id, column === target ? undefined : column)
  const heat = useWeekdayProfile(dataset.id, scopeAll ? undefined : cell.cell_id, column === target ? undefined : column, heatPeriod)

  const tsOption = useMemo<EChartsOption | null>(() => {
    const s = series.data?.series[cell.cell_id]
    if (!s) return null
    const ts = s.timestamp.map(parseTs)
    const ys = (s[column] ?? []) as (number | null)[]
    const data = ts.map((x, i) => [x, ys[i]])
    const overlay = (name: string, runs: ReturnType<typeof categoricalRuns>, lab: (v: string) => string) => ({
      name,
      type: 'line' as const,
      data: [],
      markArea: { silent: false, label: { show: false }, data: markAreaData(runs, lab) as never },
    })
    const extra = []
    if (s.period) extra.push(overlay(t.common.period, categoricalRuns(ts, s.period as string[], ['normal']), (v) => label(t.periodName, v)))
    if (s.special_day) extra.push(overlay(t.settings.specialDays, categoricalRuns(ts, s.special_day as string[], ['none']), (v) => label(t.specialDay, v)))
    if (s.local_event) extra.push(overlay(t.data.events, categoricalRuns(ts, s.local_event as string[], ['none']), (v) => v))
    if (gt.data?.outages?.length) extra.push(overlay(t.data.outages, rangesToRuns(gt.data.outages, 'outage'), () => t.data.outages))
    return {
      tooltip: { trigger: 'axis', valueFormatter: (v) => fmtNum(v as number) },
      legend: { top: 0, right: 0, type: 'scroll' },
      grid: { left: 64, right: 24, top: 36, bottom: 70 },
      xAxis: { type: 'time' },
      yAxis: { type: 'value', name: column, nameTextStyle: { align: 'left' } },
      dataZoom: [{ type: 'inside' }, { type: 'slider', height: 22, bottom: 10 }],
      series: [
        { name: column, type: 'line', data, showSymbol: false, lineStyle: { width: 1.2 }, itemStyle: { color: '#FF7900' }, connectNulls: false, ...lineDefaults(data.length) },
        ...extra,
      ],
    }
  }, [series.data, cell.cell_id, column, gt.data])

  const profileOption = useMemo<EChartsOption | null>(() => {
    const p = profiles.data?.profiles
    if (!p) return null
    const keys = Object.keys(p).sort((a, b) => PERIOD_ORDER.indexOf(a) - PERIOD_ORDER.indexOf(b))
    return {
      tooltip: { trigger: 'axis', valueFormatter: (v) => fmtNum(v as number) },
      legend: { top: 0 },
      grid: { left: 64, right: 16, top: 36, bottom: 36 },
      xAxis: { type: 'category', data: Array.from({ length: 24 }, (_, h) => `${h}`), name: t.data.hour, nameLocation: 'middle', nameGap: 24 },
      yAxis: { type: 'value', name: profiles.data?.target },
      series: keys.map((k, i) => ({
        name: label(t.periodName, k),
        type: 'line',
        smooth: true,
        showSymbol: false,
        data: p[k].mean,
        lineStyle: { width: k === 'normal' || k === 'ramadan' ? 2.5 : 1.5 },
        itemStyle: { color: PERIOD_COLORS[k] ?? colorFor(i) },
      })),
    }
  }, [profiles.data])

  const heatOption = useMemo<EChartsOption | null>(() => {
    const h = heat.data
    if (!h) return null
    const data: [number, number, number | null][] = []
    let max = 0
    h.matrix.forEach((row, d) =>
      row.forEach((v, hr) => {
        data.push([hr, d, v])
        if (v != null && v > max) max = v
      }),
    )
    return {
      tooltip: { position: 'top', formatter: (p: unknown) => {
        const v = (p as { data: [number, number, number | null] }).data
        return `${h.weekdays[v[1]]} ${v[0]}:00 — ${fmtNum(v[2])}`
      } },
      grid: { left: 84, right: 16, top: 8, bottom: 96 },
      xAxis: { type: 'category', data: h.hours.map(String), splitArea: { show: true }, name: t.data.hour, nameLocation: 'middle', nameGap: 28 },
      yAxis: { type: 'category', data: h.weekdays.map((w) => w.slice(0, 3)), inverse: true },
      visualMap: { min: 0, max: max || 1, calculable: true, orient: 'horizontal', left: 'center', bottom: 6, itemWidth: 14, itemHeight: 220, inRange: { color: ['#fff7ef', '#ffc48a', '#FF7900', '#a14300'] } },
      series: [{ type: 'heatmap', data, emphasis: { itemStyle: { borderColor: '#333', borderWidth: 1 } } }],
    }
  }, [heat.data])

  const freqOptions = [
    { value: '', label: fmt(t.data.baseFreqOption, { f: dataset.base_freq ?? '?' }) },
    ...(dataset.base_freq === '15min' ? [{ value: '15min', label: t.freq['15min'] }] : []),
    { value: 'h', label: t.freq.h },
    { value: 'D', label: t.freq.D },
  ]

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end gap-3">
        <Field label={t.common.cell} className="w-56">
          <Select value={cell.cell_id} onValueChange={onCellChange} options={cellIds.map((c) => ({ value: c, label: c }))} />
        </Field>
        <div className="flex flex-wrap gap-1.5 pb-1">
          {cell.area_type && (
            <Badge style={{ background: AREA_COLORS[cell.area_type] ?? undefined }} className="text-white">
              {label(t.area, cell.area_type)}
            </Badge>
          )}
          {cell.band != null && <Badge variant="outline">{t.data.band} {cell.band}</Badge>}
          {cell.zone_coverage && <Badge variant="outline">{cell.zone_coverage}</Badge>}
          {cell.is_synthetic && <Badge variant="warning">{t.data.synthetic}</Badge>}
        </div>
      </div>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
        <Stat label={t.data.site} value={cell.site_id ?? '—'} />
        <Stat label={t.data.capacity} value={cell.capacity_mbps != null ? `${cell.capacity_mbps} Mbps` : '—'} hint={cell.bandwidth_mhz ? `${cell.bandwidth_mhz} MHz` : undefined} />
        <Stat label={t.data.zoneDl} value={cell.zone_dl_mbps != null ? `${fmtNum(cell.zone_dl_mbps, 1)} Mbps` : '—'} />
        <Stat label={t.data.meanLoad} value={fmtPct(cell.mean_load_pct)} />
        <Stat label={t.data.maxLoad} value={fmtPct(cell.max_load_pct)} />
        <Stat label={`${t.data.mean} ${target}`} value={fmtNum(cell.mean_traffic, 1)} hint={t.data.perHour} />
      </div>

      <Card>
        <CardHeader>
          <CardTitle>{t.data.timeSeries}</CardTitle>
          <div className="flex flex-wrap items-end gap-2 pt-1">
            <Field label={t.data.column} className="w-44">
              <Select value={column} onValueChange={setColumn} options={numeric.map((c) => ({ value: c, label: c }))} />
            </Field>
            <Field label={t.common.frequency} className="w-48">
              <Select value={freq} onValueChange={setFreq} options={freqOptions} />
            </Field>
            <Field label={t.data.range}>
              <div className="flex flex-wrap gap-1">
                {(['2w', '8w', 'ramadan', 'full'] as RangeKey[]).map((k) => (
                  <Button key={k} size="sm" variant={rangeKey === k ? 'default' : 'outline'} onClick={() => setRangeKey(k)}>
                    {k === 'ramadan' ? t.periodName.ramadan : k === 'full' ? t.common.all : k}
                  </Button>
                ))}
              </div>
            </Field>
            <Field label={t.data.from} className="w-40">
              <Input type="date" value={range.from} min={start} max={end} onChange={(e) => { setCustom({ ...range, from: e.target.value }); setRangeKey('custom') }} />
            </Field>
            <Field label={t.data.to} className="w-40">
              <Input type="date" value={range.to} min={start} max={end} onChange={(e) => { setCustom({ ...range, to: e.target.value }); setRangeKey('custom') }} />
            </Field>
          </div>
        </CardHeader>
        <CardContent>
          {series.error ? (
            <ErrorState error={series.error} onRetry={() => series.refetch()} />
          ) : !tsOption ? (
            <ChartSkeleton height={360} />
          ) : (
            <>
              {series.data?.downsample.applied && (
                <p className="mb-2 text-xs text-muted-foreground">{fmt(t.data.downsampled, { note: series.data.downsample.note ?? '' })}</p>
              )}
              <Chart option={tsOption} height={360} loading={series.isFetching} />
              <p className="mt-1 text-xs text-muted-foreground">
                {range.from} → {range.to} · {t.common.frequency}: {series.data?.freq}
              </p>
            </>
          )}
        </CardContent>
      </Card>

      <div className="flex items-center gap-3">
        <Switch checked={scopeAll} onCheckedChange={setScopeAll} label={scopeAll ? t.data.scopeAll : fmt(t.data.scopeCell, { cell: cell.cell_id })} />
      </div>
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>{t.data.hourlyProfile}</CardTitle>
            <CardDescription>{profiles.data?.unit}</CardDescription>
          </CardHeader>
          <CardContent>
            {profiles.error ? <ErrorState error={profiles.error} /> : !profileOption ? <ChartSkeleton /> : <Chart option={profileOption} height={300} />}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <div className="flex flex-wrap items-end justify-between gap-2">
              <div>
                <CardTitle>{t.data.heatmap}</CardTitle>
                <CardDescription>{heat.data?.unit}</CardDescription>
              </div>
              <Select
                className="w-44"
                value={heatPeriod}
                onValueChange={setHeatPeriod}
                aria-label={t.data.heatmapPeriod}
                options={[{ value: '', label: t.data.allPeriods }, ...PERIOD_ORDER.map((p) => ({ value: p, label: label(t.periodName, p) }))]}
              />
            </div>
          </CardHeader>
          <CardContent>
            {heat.error ? <ErrorState error={heat.error} /> : !heatOption ? <ChartSkeleton /> : <Chart option={heatOption} height={300} loading={heat.isFetching} />}
          </CardContent>
        </Card>
      </div>
    </div>
  )
}

export function NoCell() {
  return <Empty>{t.data.pickCell}</Empty>
}
