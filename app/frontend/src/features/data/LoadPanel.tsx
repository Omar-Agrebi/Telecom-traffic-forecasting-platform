import { useMemo, useState } from 'react'
import type { EChartsOption } from 'echarts'
import { Chart } from '@/components/Chart'
import { ChartSkeleton, Empty, ErrorState } from '@/components/States'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { fmt, label, t } from '@/i18n'
import { AREA_COLORS, loadColor } from '@/lib/chart'
import { fmtNum, fmtPct } from '@/lib/format'
import { useVizLoad, type LoadData } from './vizApi'

const pct = (v: number) => `${fmtNum(v * 100, 1)} %`

function boxOption(d: LoadData): EChartsOption {
  const areas = Object.keys(d.areas).sort((a, b) => d.areas[b].box[4] - d.areas[a].box[4])
  return {
    tooltip: {
      trigger: 'item',
      formatter: (p: unknown) => {
        const name = (p as { name: string }).name
        const a = d.areas[name]
        if (!a) return name
        const [p5, p25, p50, p75, p95, p99] = a.box
        return `<b>${label(t.area, name)}</b> (${fmt(t.dataX.nCellsN, { n: a.n_cells })})<br/>p5 ${pct(p5)} · p25 ${pct(p25)} · p50 ${pct(p50)}<br/>p75 ${pct(p75)} · p95 ${pct(p95)} · p99 ${pct(p99)}<br/>${t.dataX.max} ${pct(a.max ?? 0)} · ${t.dataX.mean} ${pct(a.mean ?? 0)}`
      },
    },
    grid: { left: 84, right: 24, top: 16, bottom: 44 },
    yAxis: { type: 'category', data: areas, inverse: true, axisLabel: { formatter: (v: string) => label(t.area, v) } },
    xAxis: { type: 'value', name: t.dataX.loadPct, nameLocation: 'middle', nameGap: 28, axisLabel: { formatter: (v: number) => `${Math.round(v * 100)}%` } },
    series: [
      {
        type: 'boxplot',
        data: areas.map((a) => ({ name: a, value: d.areas[a].box.slice(0, 5), itemStyle: { color: 'transparent', borderColor: AREA_COLORS[a] ?? '#888', borderWidth: 2 } })),
      },
      { type: 'scatter', name: 'p99', symbol: 'diamond', symbolSize: 8, itemStyle: { color: '#D92D20' }, data: areas.map((a) => [d.areas[a].box[5], a]) },
      { type: 'scatter', name: t.dataX.max, symbol: 'pin', symbolSize: 12, itemStyle: { color: '#111827' }, data: areas.map((a) => [d.areas[a].max ?? 0, a]) },
    ],
  }
}

function histOption(d: LoadData): EChartsOption {
  const e = d.histogram_edges
  const mids = e.slice(0, -1).map((x, i) => (x + e[i + 1]) / 2)
  return {
    tooltip: { trigger: 'axis', valueFormatter: (v) => `${fmtNum(v as number, 2)} %` },
    legend: { top: 0 },
    grid: { left: 56, right: 16, top: 36, bottom: 44 },
    xAxis: { type: 'category', data: mids.map((m) => `${fmtNum(m * 100, 0)}`), name: t.dataX.loadPct, nameLocation: 'middle', nameGap: 28 },
    yAxis: { type: 'log', min: 0.001, name: t.dataX.shareSlots, nameGap: 12 },
    series: Object.entries(d.areas).map(([a, s]) => ({
      name: label(t.area, a),
      type: 'line',
      showSymbol: false,
      smooth: true,
      lineStyle: { width: 2 },
      itemStyle: { color: AREA_COLORS[a] ?? '#888' },
      data: s.histogram.map((c) => Math.max(0.001, (c / s.n) * 100)),
    })),
  }
}

export function LoadPanel({ datasetId, onSelect }: { datasetId: string; onSelect: (id: string) => void }) {
  const q = useVizLoad(datasetId)
  const [all, setAll] = useState(false)
  const box = useMemo(() => (q.data?.available ? boxOption(q.data) : null), [q.data])
  const hist = useMemo(() => (q.data?.available ? histOption(q.data) : null), [q.data])
  const ranked = q.data?.ranked ?? []
  const shown = all ? ranked : ranked.slice(0, 15)
  const top = Math.max(0.01, ...ranked.map((r) => r.p95_load))

  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  if (q.data && !q.data.available) return <Empty>{t.dataX.noLoad}</Empty>
  return (
    <div className="flex flex-col gap-4">
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>{t.dataX.loadBoxTitle}</CardTitle>
            <CardDescription>{t.dataX.loadBoxHint}</CardDescription>
          </CardHeader>
          <CardContent>{box ? <Chart option={box} height={280} /> : <ChartSkeleton height={280} />}</CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>{t.dataX.loadHistTitle}</CardTitle>
            <CardDescription>{t.dataX.loadHistHint}</CardDescription>
          </CardHeader>
          <CardContent>{hist ? <Chart option={hist} height={280} /> : <ChartSkeleton height={280} />}</CardContent>
        </Card>
      </div>
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle>{t.dataX.rankTitle}</CardTitle>
              <CardDescription>{t.dataX.rankHint}</CardDescription>
            </div>
            {ranked.length > 15 && (
              <Button size="sm" variant="outline" onClick={() => setAll((v) => !v)}>
                {all ? t.dataX.showTop : fmt(t.dataX.showAll, { n: ranked.length })}
              </Button>
            )}
          </div>
        </CardHeader>
        <CardContent className="max-h-[520px] overflow-y-auto p-0">
          <Table>
            <TableHeader className="sticky top-0 bg-card">
              <TableRow>
                <TableHead>#</TableHead>
                <TableHead>{t.common.cell}</TableHead>
                <TableHead>{t.data.byArea}</TableHead>
                <TableHead>{t.data.band}</TableHead>
                <TableHead className="min-w-48">{t.dataX.mP95}</TableHead>
                <TableHead className="text-right">{t.dataX.mMeanLoad}</TableHead>
                <TableHead className="text-right">{t.dataX.max}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {shown.map((r, i) => (
                <TableRow key={r.cell_id} className="cursor-pointer" onClick={() => onSelect(r.cell_id)}>
                  <TableCell className="text-muted-foreground">{i + 1}</TableCell>
                  <TableCell className="font-medium">{r.cell_id}</TableCell>
                  <TableCell>
                    <span className="inline-flex items-center gap-1.5">
                      <span className="size-2 rounded-full" style={{ background: AREA_COLORS[r.area_type ?? ''] ?? '#888' }} />
                      {label(t.area, r.area_type)}
                    </span>
                  </TableCell>
                  <TableCell>{r.band}</TableCell>
                  <TableCell>
                    <div className="flex items-center gap-2">
                      <div className="h-2.5 flex-1 overflow-hidden rounded bg-muted">
                        <div className="h-full rounded" style={{ width: `${(r.p95_load / top) * 100}%`, background: loadColor(r.p95_load, top) }} />
                      </div>
                      <span className="w-14 text-right text-xs tabular-nums">{fmtPct(r.p95_load)}</span>
                    </div>
                  </TableCell>
                  <TableCell className="tabular text-right">{fmtPct(r.mean_load)}</TableCell>
                  <TableCell className="tabular text-right">{fmtPct(r.max_load)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </div>
  )
}
