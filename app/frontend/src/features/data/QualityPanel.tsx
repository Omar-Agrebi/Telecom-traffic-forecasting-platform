import { useMemo, useState } from 'react'
import type { EChartsOption } from 'echarts'
import { Chart } from '@/components/Chart'
import { ChartSkeleton, Empty, ErrorState } from '@/components/States'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Stat } from '@/components/ui/misc'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { fmt, label, t } from '@/i18n'
import { AREA_COLORS } from '@/lib/chart'
import { fmtInt, fmtNum, fmtPct, fmtTs, parseTs } from '@/lib/format'
import { useVizQuality, type QualityData } from './vizApi'

const OUTAGE = '#D92D20'
const ANOMALY = '#E0A800'

function timelineOption(q: QualityData): EChartsOption {
  const ids = q.per_cell.map((c) => c.cell_id).sort()
  const many = ids.length > 30
  return {
    tooltip: {
      formatter: (p: unknown) => {
        const d = (p as { data: { kind: string; cell: string; start: string; end: string; extra: string } }).data
        return `<b>${d.kind}</b> · ${d.cell}<br/>${fmtTs(d.start)} → ${fmtTs(d.end)}<br/>${d.extra}`
      },
    },
    legend: { top: 0 },
    grid: { left: many ? 16 : 90, right: 16, top: 34, bottom: 56 },
    dataZoom: [{ type: 'slider', xAxisIndex: 0, bottom: 6, height: 18 }],
    xAxis: { type: 'time', min: parseTs(q.start), max: parseTs(q.end) },
    yAxis: { type: 'category', data: ids, inverse: true, axisLabel: { show: !many }, axisTick: { show: !many } },
    series: [
      {
        name: t.dataX.outages,
        type: 'scatter',
        symbol: 'rect',
        symbolSize: (_v: unknown, p: unknown) => [Math.max(4, ((p as { data: { hours: number } }).data.hours ?? 1) * 4), 5],
        itemStyle: { color: OUTAGE },
        data: q.outages.map((o) => ({ value: [parseTs(o.start), o.cell_id], hours: o.hours, kind: t.dataX.outage, cell: o.cell_id, start: o.start, end: o.end, extra: `${fmtNum(o.hours, 2)} h` })),
      },
      {
        name: t.dataX.anomalies,
        type: 'scatter',
        symbol: 'diamond',
        symbolSize: 9,
        itemStyle: { color: ANOMALY, borderColor: '#111', borderWidth: 0.5 },
        data: q.anomalies.map((a) => ({ value: [parseTs(a.start), a.cell_id], kind: t.dataX.anomaly, cell: a.cell_id, start: a.start, end: a.end, extra: `x${fmtNum(a.factor, 2)}` })),
      },
    ],
  }
}

function dailyOption(q: QualityData): EChartsOption {
  return {
    tooltip: { trigger: 'axis' },
    grid: { left: 56, right: 16, top: 24, bottom: 36 },
    xAxis: { type: 'time', min: parseTs(q.start), max: parseTs(q.end) },
    yAxis: { type: 'value', name: t.dataX.outageHoursDay, nameGap: 12 },
    series: [{ type: 'bar', name: t.dataX.outageHoursDay, itemStyle: { color: OUTAGE }, data: q.outages_by_day.map((d) => [parseTs(d.date), d.hours]) }],
  }
}

export function QualityPanel({ datasetId, onSelect }: { datasetId: string; onSelect: (id: string) => void }) {
  const q = useVizQuality(datasetId)
  const [all, setAll] = useState(false)
  const d = q.data
  const tl = useMemo(() => (d ? timelineOption(d) : null), [d])
  const daily = useMemo(() => (d && d.outages_by_day.length ? dailyOption(d) : null), [d])
  const cells = useMemo(() => [...(d?.per_cell ?? [])].sort((a, b) => (b.missing_pct ?? 0) - (a.missing_pct ?? 0) || b.n_anomalies - a.n_anomalies), [d])
  const shown = all ? cells : cells.slice(0, 15)
  const maxMiss = Math.max(1e-6, ...cells.map((c) => c.missing_pct ?? 0))
  const totalHours = d?.outages.reduce((a, o) => a + o.hours, 0) ?? 0
  const meanMiss = cells.length ? cells.reduce((a, c) => a + (c.missing_pct ?? 0), 0) / cells.length : null

  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  if (!d) return <ChartSkeleton height={360} />
  return (
    <div className="flex flex-col gap-4">
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Stat label={t.dataX.outages} value={fmtInt(d.outages.length)} hint={d.available ? `${fmtNum(totalHours, 0)} h` : t.dataX.noGroundTruth} />
        <Stat label={t.dataX.anomalies} value={fmtInt(d.anomalies.length)} hint={t.dataX.anomalyHint} />
        <Stat label={t.dataX.missingSlots} value={fmtPct(meanMiss, 2)} hint={t.dataX.missingHint} />
        <Stat label={t.dataX.worstCell} value={cells[0]?.cell_id ?? '—'} hint={cells[0] ? fmtPct(cells[0].missing_pct, 2) : undefined} />
      </div>
      {!d.available && <Empty>{t.dataX.noGroundTruth}</Empty>}
      {d.available && (
        <Card>
          <CardHeader>
            <CardTitle>{t.dataX.timelineTitle}</CardTitle>
            <CardDescription>{t.dataX.timelineHint}</CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-2">
            {tl && <Chart option={tl} height={d.per_cell.length > 30 ? 460 : 340} />}
            {daily && <Chart option={daily} height={160} />}
          </CardContent>
        </Card>
      )}
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle>{t.dataX.missingTitle}</CardTitle>
              <CardDescription>{t.dataX.missingTableHint}</CardDescription>
            </div>
            {cells.length > 15 && (
              <Button size="sm" variant="outline" onClick={() => setAll((v) => !v)}>
                {all ? t.dataX.showTop : fmt(t.dataX.showAll, { n: cells.length })}
              </Button>
            )}
          </div>
        </CardHeader>
        <CardContent className="max-h-[480px] overflow-y-auto p-0">
          <Table>
            <TableHeader className="sticky top-0 bg-card">
              <TableRow>
                <TableHead>{t.common.cell}</TableHead>
                <TableHead>{t.data.byArea}</TableHead>
                <TableHead className="min-w-44">{t.dataX.missingSlots}</TableHead>
                <TableHead className="text-right">{t.dataX.outages}</TableHead>
                <TableHead className="text-right">{t.dataX.anomalies}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {shown.map((c) => (
                <TableRow key={c.cell_id} className="cursor-pointer" onClick={() => onSelect(c.cell_id)}>
                  <TableCell className="font-medium">{c.cell_id}</TableCell>
                  <TableCell>
                    <span className="inline-flex items-center gap-1.5">
                      <span className="size-2 rounded-full" style={{ background: AREA_COLORS[c.area_type ?? ''] ?? '#888' }} />
                      {label(t.area, c.area_type)}
                    </span>
                  </TableCell>
                  <TableCell>
                    <div className="flex items-center gap-2">
                      <div className="h-2.5 flex-1 overflow-hidden rounded bg-muted">
                        <div className="h-full rounded" style={{ width: `${((c.missing_pct ?? 0) / maxMiss) * 100}%`, background: OUTAGE }} />
                      </div>
                      <span className="w-16 text-right text-xs tabular-nums">{fmtPct(c.missing_pct, 2)}</span>
                    </div>
                  </TableCell>
                  <TableCell className="tabular text-right">{c.n_outages} ({fmtNum(c.outage_hours, 1)} h)</TableCell>
                  <TableCell className="tabular text-right">{c.n_anomalies}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </div>
  )
}
