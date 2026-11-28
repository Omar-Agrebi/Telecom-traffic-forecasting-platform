import { useMemo, useState } from 'react'
import type { EChartsOption } from 'echarts'
import type { Cell } from '@/api/types'
import { Chart } from '@/components/Chart'
import { ChartSkeleton, Empty, ErrorState } from '@/components/States'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { fmt, label, t } from '@/i18n'
import { fmtInt, fmtNum } from '@/lib/format'
import { ChartTitle, ScopePicker } from './viz'
import { HEAT_COLORS, PERIOD_COLORS, weekdayHeatmapOption } from './vizUtils'
import { useVizCalendar, useVizHeatmap, type CalendarData, type Scope } from './vizApi'

const EVENT_COLOR = '#2463C9'
const HOLIDAY_COLOR = '#D92D20'
const EID_COLOR = '#1A8F4C'

function calendarOption(c: CalendarData): EChartsOption {
  const vals = c.days.map((d) => d.mb).filter((v): v is number => v != null)
  const byDate = new Map(c.days.map((d) => [d.date, d]))
  const pts = (pred: (d: CalendarData['days'][number]) => boolean) => c.days.filter(pred).map((d) => [d.date, d.mb ?? 0])
  return {
    tooltip: {
      formatter: (p: unknown) => {
        const v = (p as { data: [string, number] }).data
        const d = byDate.get(v[0])
        if (!d) return ''
        const bits = [`<b>${d.date}</b>`, `${fmtNum(d.mb, 0)} ${t.dataX.mbPerCellDay}`, `${t.dataX.period}: ${label(t.periodName, d.period)}`]
        if (d.special_day !== 'none') bits.push(label(t.specialDay, d.special_day))
        if (d.events) bits.push(fmt(t.dataX.nEvents, { n: d.events }))
        return bits.join('<br/>')
      },
    },
    visualMap: {
      type: 'continuous',
      min: Math.min(...vals),
      max: Math.max(...vals),
      calculable: true,
      orient: 'horizontal',
      left: 'center',
      bottom: 0,
      itemWidth: 14,
      itemHeight: 200,
      precision: 0,
      seriesIndex: 0,
      inRange: { color: HEAT_COLORS },
    },
    calendar: {
      top: 34,
      left: 36,
      right: 12,
      range: [c.days[0].date, c.days[c.days.length - 1].date],
      cellSize: [15, 15],
      orient: 'horizontal',
      yearLabel: { show: false },
      dayLabel: { firstDay: 1, nameMap: ['S', 'M', 'T', 'W', 'T', 'F', 'S'], fontSize: 10 },
      monthLabel: { nameMap: 'en', fontSize: 11 },
      itemStyle: { borderWidth: 2, borderColor: 'rgba(127,127,127,0.12)' },
      splitLine: { lineStyle: { color: 'rgba(127,127,127,0.5)', width: 1 } },
    },
    series: [
      { type: 'heatmap', coordinateSystem: 'calendar', data: c.days.filter((d) => d.mb != null).map((d) => [d.date, d.mb]) },
      { type: 'scatter', coordinateSystem: 'calendar', name: 'holiday', symbol: 'triangle', symbolSize: 8, itemStyle: { color: HOLIDAY_COLOR, borderColor: '#fff', borderWidth: 0.5 }, data: pts((d) => d.special_day === 'holiday'), z: 5 },
      { type: 'scatter', coordinateSystem: 'calendar', name: 'eid', symbol: 'diamond', symbolSize: 9, itemStyle: { color: EID_COLOR, borderColor: '#fff', borderWidth: 0.5 }, data: pts((d) => d.special_day === 'eid'), z: 5 },
      { type: 'scatter', coordinateSystem: 'calendar', name: 'event', symbol: 'circle', symbolSize: 5, symbolOffset: [0, 5], itemStyle: { color: EVENT_COLOR, borderColor: '#fff', borderWidth: 0.5 }, data: pts((d) => d.events > 0), z: 6 },
    ],
  }
}

/** Strip of consecutive period segments (ramadan, summer, school break) over the whole range. */
function PeriodStrip({ days }: { days: CalendarData['days'] }) {
  const segs: { period: string; n: number; from: string; to: string }[] = []
  for (const d of days) {
    const last = segs[segs.length - 1]
    if (last && last.period === d.period) {
      last.n += 1
      last.to = d.date
    } else segs.push({ period: d.period, n: 1, from: d.date, to: d.date })
  }
  return (
    <div className="flex h-5 w-full overflow-hidden rounded border border-border" role="img" aria-label={t.dataX.periodStrip}>
      {segs.map((s, i) => (
        <div
          key={i}
          style={{ flexGrow: s.n, background: s.period === 'normal' ? 'transparent' : PERIOD_COLORS[s.period] ?? '#888', opacity: s.period === 'normal' ? 1 : 0.85 }}
          title={`${label(t.periodName, s.period)}: ${s.from} → ${s.to}`}
        />
      ))}
    </div>
  )
}

function Key({ color, shape, text }: { color: string; shape: 'square' | 'triangle' | 'diamond' | 'circle'; text: string }) {
  const cls = shape === 'circle' ? 'rounded-full' : shape === 'diamond' ? 'rotate-45' : shape === 'triangle' ? 'rounded-sm' : 'rounded-sm'
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className={`inline-block size-2.5 ${cls}`} style={{ background: color }} />
      {text}
    </span>
  )
}

export function PatternsPanel({ datasetId, cells, initialScope }: { datasetId: string; cells: Cell[]; initialScope?: Scope }) {
  const [scope, setScope] = useState<Scope>(initialScope ?? {})
  const heat = useVizHeatmap(datasetId, scope)
  const cal = useVizCalendar(datasetId, scope)
  const heatOpt = useMemo(() => (heat.data ? weekdayHeatmapOption(heat.data.weekdays, heat.data.hours, heat.data.matrix, heat.data.target) : null), [heat.data])
  const calOpt = useMemo(() => (cal.data && cal.data.days.length ? calendarOption(cal.data) : null), [cal.data])
  const periodsInRange = Array.from(new Set(cal.data?.days.map((d) => d.period).filter((p) => p !== 'normal') ?? []))

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm text-muted-foreground">{t.dataX.scope}</span>
        <ScopePicker cells={cells} value={scope} onChange={setScope} />
        {heat.data && <span className="text-xs text-muted-foreground">{fmt(t.dataX.nCellsAveraged, { n: heat.data.n_cells })}</span>}
      </div>
      <Card>
        <CardHeader>
          <CardTitle>{t.dataX.heatmapTitle}</CardTitle>
          <CardDescription>{t.dataX.heatmapHint}</CardDescription>
        </CardHeader>
        <CardContent>
          {heat.error ? <ErrorState error={heat.error} onRetry={() => heat.refetch()} /> : heatOpt ? <Chart option={heatOpt} height={340} /> : <ChartSkeleton height={340} />}
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>{t.dataX.calendarTitle}</CardTitle>
          <CardDescription>{t.dataX.calendarHint}</CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-3">
          {cal.error ? (
            <ErrorState error={cal.error} onRetry={() => cal.refetch()} />
          ) : cal.data && !cal.data.days.length ? (
            <Empty />
          ) : calOpt && cal.data ? (
            <>
              <div className="overflow-x-auto">
                <div className="min-w-[900px]">
                  <ChartTitle title={t.dataX.periodStrip} />
                  <PeriodStrip days={cal.data.days} />
                  <Chart option={calOpt} height={250} />
                </div>
              </div>
              <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
                {periodsInRange.map((p) => (
                  <Key key={p} color={PERIOD_COLORS[p] ?? '#888'} shape="square" text={label(t.periodName, p)} />
                ))}
                <Key color={HOLIDAY_COLOR} shape="triangle" text={t.specialDay.holiday} />
                <Key color={EID_COLOR} shape="diamond" text={t.specialDay.eid} />
                <Key color={EVENT_COLOR} shape="circle" text={fmt(t.dataX.eventsLegend, { n: fmtInt(cal.data.n_events) })} />
              </div>
            </>
          ) : (
            <ChartSkeleton height={250} />
          )}
        </CardContent>
      </Card>
    </div>
  )
}
