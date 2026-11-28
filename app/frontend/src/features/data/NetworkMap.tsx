import { useMemo, useState, type ReactNode } from 'react'
import type { Cell } from '@/api/types'
import { CellMap, LegendItem, type MapPoint } from '@/components/CellMap'
import { Empty, ErrorState, Loading } from '@/components/States'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Select } from '@/components/ui/select'
import { fmt, label, t } from '@/i18n'
import { AREA_COLORS, loadColor } from '@/lib/chart'
import { fmtNum, fmtPct } from '@/lib/format'
import { useVizCells, type CellMetric } from './vizApi'

type Metric = 'area' | 'traffic' | 'p95_load' | 'rsrp' | 'coverage'

const COVERAGE_COLORS: Record<string, string> = {
  none: '#9d9da6',
  '2G': '#B25E00',
  '3G': '#E0A800',
  '4G': '#2463C9',
  '4G+': '#1A8F4C',
  '5G': '#8E44AD',
}

interface Scale {
  value: (c: CellMetric) => number | null | undefined
  /** true when a low value is the bad one (RSRP). */
  reverse?: boolean
  fmt: (v: number) => string
}

const SCALES: Record<'traffic' | 'p95_load' | 'rsrp', Scale> = {
  traffic: { value: (c) => c.mean_traffic, fmt: (v) => `${fmtNum(v, 0)} MB` },
  p95_load: { value: (c) => c.p95_load, fmt: (v) => fmtPct(v, 0) },
  rsrp: { value: (c) => c.avg_rsrp, reverse: true, fmt: (v) => `${fmtNum(v, 0)} dBm` },
}

function colorOf(scale: Scale, v: number | null | undefined, lo: number, hi: number): string {
  if (v == null || !Number.isFinite(v)) return '#9d9da6'
  const x = hi > lo ? (v - lo) / (hi - lo) : 0
  return loadColor(scale.reverse ? 1 - x : x)
}

function MiniStats({ c, onOpen }: { c: CellMetric; onOpen: () => void }) {
  const rows: [string, string][] = [
    [t.dataX.mTraffic, c.mean_traffic != null ? `${fmtNum(c.mean_traffic, 0)} MB` : '—'],
    [t.dataX.mP95, fmtPct(c.p95_load)],
    [t.dataX.mMeanLoad, fmtPct(c.mean_load)],
    [t.dataX.mRsrp, c.avg_rsrp != null ? `${fmtNum(c.avg_rsrp, 0)} dBm` : '—'],
    [t.dataX.mCoverage, c.zone_coverage ? `${c.zone_coverage}${c.zone_dl_mbps != null ? ` · ${fmtNum(c.zone_dl_mbps, 0)} Mbps` : ''}` : '—'],
    [t.dataX.mMissing, fmtPct(c.missing_pct, 2)],
  ]
  return (
    <div className="min-w-44 text-xs">
      <div className="mb-1 text-sm font-semibold">{c.cell_id}</div>
      <div className="mb-1 text-muted-foreground">
        {label(t.area, c.area_type)} · {t.data.band} {c.band} · {c.capacity_mbps} Mbps
      </div>
      <table className="w-full">
        <tbody>
          {rows.map(([k, v]) => (
            <tr key={k}>
              <td className="pr-3 text-muted-foreground">{k}</td>
              <td className="text-right tabular-nums">{v}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <Button size="sm" variant="outline" className="mt-2 w-full" onClick={onOpen}>
        {t.dataX.openExplorer}
      </Button>
    </div>
  )
}

function GradientLegend({ title, lo, hi, reverse }: { title: string; lo: string; hi: string; reverse?: boolean }) {
  const g = 'linear-gradient(90deg, rgb(26,143,76), rgb(231,196,33), rgb(255,121,0), rgb(217,45,32))'
  const gr = 'linear-gradient(90deg, rgb(217,45,32), rgb(255,121,0), rgb(231,196,33), rgb(26,143,76))'
  return (
    <div className="flex flex-col gap-1">
      <span>{title}</span>
      <div className="flex items-center gap-1.5">
        <span>{lo}</span>
        <span className="h-2 w-28 rounded" style={{ background: reverse ? gr : g }} />
        <span>{hi}</span>
      </div>
    </div>
  )
}

export function NetworkMap({
  datasetId,
  cells,
  selected,
  onSelect,
  onOpen,
}: {
  datasetId: string
  cells: Cell[]
  selected?: string
  onSelect: (id: string) => void
  onOpen: (id: string) => void
}) {
  const metrics = useVizCells(datasetId)
  const [metric, setMetric] = useState<Metric>('p95_load')
  const [sizeByTraffic, setSizeByTraffic] = useState(true)

  const rows = useMemo(() => {
    const m = new Map((metrics.data?.cells ?? []).map((c) => [c.cell_id, c]))
    return cells.filter((c) => c.lat != null && c.lon != null).map((c) => ({ ...(m.get(c.cell_id) ?? ({ cell_id: c.cell_id } as CellMetric)), lat: c.lat, lon: c.lon }))
  }, [cells, metrics.data])

  const { points, legend } = useMemo(() => {
    const traffic = rows.map((r) => r.mean_traffic).filter((v): v is number => v != null)
    const tMax = Math.max(1, ...traffic)
    const radius = (r: CellMetric) => (sizeByTraffic && r.mean_traffic != null ? 5 + 9 * Math.sqrt(r.mean_traffic / tMax) : 7)
    let colour: (r: CellMetric) => string
    let leg: ReactNode
    if (metric === 'area') {
      colour = (r) => AREA_COLORS[r.area_type ?? ''] ?? '#888'
      leg = Array.from(new Set(rows.map((r) => r.area_type ?? ''))).map((a) => <LegendItem key={a} color={AREA_COLORS[a] ?? '#888'} label={label(t.area, a)} />)
    } else if (metric === 'coverage') {
      colour = (r) => COVERAGE_COLORS[r.zone_coverage ?? ''] ?? '#9d9da6'
      leg = Array.from(new Set(rows.map((r) => r.zone_coverage ?? '?'))).sort().map((a) => <LegendItem key={a} color={COVERAGE_COLORS[a] ?? '#9d9da6'} label={a} />)
    } else {
      const key = metric === 'traffic' ? 'traffic' : metric === 'rsrp' ? 'rsrp' : 'p95_load'
      const sc = SCALES[key]
      const vals = rows.map(sc.value).filter((v): v is number => v != null && Number.isFinite(v))
      const lo = vals.length ? Math.min(...vals) : 0
      const hi = vals.length ? Math.max(...vals) : 1
      colour = (r) => colorOf(sc, sc.value(r), lo, hi)
      leg = <GradientLegend title={t.dataX.metricName[metric]} lo={sc.fmt(lo)} hi={sc.fmt(hi)} reverse={sc.reverse} />
    }
    const pts: MapPoint[] = rows.map((r) => ({
      id: r.cell_id,
      lat: r.lat!,
      lon: r.lon!,
      color: colour(r),
      radius: radius(r),
      selected: r.cell_id === selected,
      tooltip: (
        <div className="text-xs">
          <b>{r.cell_id}</b> · {label(t.area, r.area_type)}
          <br />
          {t.dataX.mTraffic}: {r.mean_traffic != null ? `${fmtNum(r.mean_traffic, 0)} MB` : '—'} · p95 {t.dataX.loadShort}: {fmtPct(r.p95_load)}
        </div>
      ),
      popup: <MiniStats c={r} onOpen={() => onOpen(r.cell_id)} />,
    }))
    return { points: pts, legend: leg }
  }, [rows, metric, sizeByTraffic, selected, onOpen])

  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-end justify-between gap-2">
          <div>
            <CardTitle>{t.data.map}</CardTitle>
            <CardDescription>{t.dataX.mapHint}</CardDescription>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <input type="checkbox" checked={sizeByTraffic} onChange={(e) => setSizeByTraffic(e.target.checked)} />
              {t.dataX.sizeByTraffic}
            </label>
            <Select
              className="w-48"
              aria-label={t.data.colourBy}
              value={metric}
              onValueChange={(v) => setMetric(v as Metric)}
              options={(Object.keys(t.dataX.metricName) as Metric[]).map((k) => ({ value: k, label: `${t.data.colourBy}: ${t.dataX.metricName[k]}` }))}
            />
          </div>
        </div>
      </CardHeader>
      <CardContent>
        {metrics.error && <ErrorState error={metrics.error} onRetry={() => metrics.refetch()} />}
        {!points.length ? (
          metrics.isLoading ? <Loading /> : <Empty>{t.data.noCoords}</Empty>
        ) : (
          <CellMap points={points} onSelect={onSelect} height={460} legend={legend} />
        )}
        {selected && <p className="mt-2 text-xs text-muted-foreground">{fmt(t.dataX.selectedCell, { cell: selected })}</p>}
      </CardContent>
    </Card>
  )
}
