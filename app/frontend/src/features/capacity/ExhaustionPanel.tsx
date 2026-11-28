import { useMemo, useState } from 'react'
import { CellMap, type MapPoint } from '@/components/CellMap'
import { ChartSkeleton, ErrorState } from '@/components/States'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow, SortableHead } from '@/components/ui/table'
import { fmt, label, t } from '@/i18n'
import { fmtInt, fmtNum } from '@/lib/format'
import { cn, sortRows, type SortDir } from '@/lib/utils'
import { useCapacityCell, type CapacityData, type CapCell } from './api'
import { FanChart } from './FanChart'
import { fmtMonths, monthsColor, pctTxt, STATUS_VARIANT } from './utils'

type SortKey = 'cell' | 'area' | 'band' | 'capacity' | 'load' | 'growth' | 'months' | 'peak'

const SORTERS: Record<SortKey, (r: CapCell) => unknown> = {
  cell: (r) => r.cell_id,
  area: (r) => r.area_type,
  band: (r) => Number(r.band),
  capacity: (r) => r.capacity_mbps,
  load: (r) => r.current_p95_load,
  growth: (r) => r.growth_pct_month,
  months: (r) => r.months_to_threshold ?? (r.months_trend != null ? 1000 + r.months_trend : 1e6),
  peak: (r) => r.peak_load_horizon,
}

export function CellTable({ data, selected, onSelect }: { data: CapacityData; selected?: string; onSelect: (id: string) => void }) {
  const [key, setKey] = useState<SortKey>('months')
  const [dir, setDir] = useState<SortDir>('asc')
  const rows = useMemo(() => sortRows(data.cells, SORTERS[key], dir), [data.cells, key, dir])
  const H = data.horizon_months
  const head = (k: SortKey, lab: string, cls?: string) => (
    <SortableHead
      label={lab}
      active={key === k}
      dir={dir}
      className={cls}
      onSort={() => {
        if (key === k) setDir(dir === 'asc' ? 'desc' : 'asc')
        else {
          setKey(k)
          setDir(k === 'load' || k === 'growth' || k === 'peak' ? 'desc' : 'asc')
        }
      }}
    />
  )
  return (
    <div className="max-h-[520px] overflow-auto">
      <Table>
        <TableHeader className="sticky top-0 z-10 bg-card">
          <TableRow>
            {head('cell', t.capacity.colCell)}
            {head('area', t.capacity.colArea)}
            {head('band', t.capacity.colBand)}
            {head('capacity', t.capacity.colCapacity, 'text-right')}
            {head('load', t.capacity.colLoad, 'text-right')}
            {head('growth', t.capacity.colGrowth, 'text-right')}
            {head('months', t.capacity.colMonths, 'text-right')}
            <TableHead className="text-right">{t.capacity.colRange}</TableHead>
            {head('peak', t.capacity.colPeak, 'text-right')}
            <TableHead>{t.capacity.colStatus}</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map((r) => (
            <TableRow
              key={r.cell_id}
              onClick={() => onSelect(r.cell_id)}
              className={cn('cursor-pointer', selected === r.cell_id && 'bg-primary-soft')}
              aria-selected={selected === r.cell_id}
            >
              <TableCell className="font-medium">{r.cell_id}</TableCell>
              <TableCell>{label(t.area, r.area_type)}</TableCell>
              <TableCell className="tabular">{r.band ?? '—'}</TableCell>
              <TableCell className="tabular text-right">{fmtInt(r.capacity_mbps)}</TableCell>
              <TableCell className="tabular text-right">{pctTxt(r.current_p95_load)}</TableCell>
              <TableCell className="tabular text-right">{r.growth_pct_month == null ? '—' : `${fmtNum(r.growth_pct_month, 2)} %`}</TableCell>
              <TableCell className="tabular text-right font-medium">
                {r.months_to_threshold != null ? (
                  fmtMonths(r.months_to_threshold, H)
                ) : (
                  <span className="text-muted-foreground" title={t.capacity.kpiMedianHelp}>
                    {fmtMonths(null, H)}
                    {r.months_trend != null && <span className="ml-1 text-xs">({fmt(t.capacity.trendOnly, { v: fmtMonths(r.months_trend, 600) })})</span>}
                  </span>
                )}
              </TableCell>
              <TableCell className="tabular text-right text-xs text-muted-foreground">
                {r.months_earliest == null ? '—' : `${fmtMonths(r.months_earliest, H)} – ${fmtMonths(r.months_latest, H)}`}
              </TableCell>
              <TableCell className="tabular text-right">{pctTxt(r.peak_load_horizon)}</TableCell>
              <TableCell>
                <Badge variant={STATUS_VARIANT[r.status]}>{label(t.capacity.status, r.status)}</Badge>
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  )
}

export function CellFan({
  datasetId,
  cellId,
  threshold,
  horizon,
  scenarioFactor,
  scenarioGrowth,
}: {
  datasetId: string
  cellId?: string
  threshold: number
  horizon: number
  scenarioFactor?: number
  scenarioGrowth?: number
}) {
  const q = useCapacityCell(datasetId, cellId, threshold, horizon)
  const withScn = scenarioFactor != null && (scenarioFactor !== 1 || (scenarioGrowth ?? 0) !== 0)
  const s = useCapacityCell(datasetId, cellId, threshold, horizon, scenarioFactor ?? 1, scenarioGrowth ?? 0, withScn)
  const d = q.data
  return (
    <Card>
      <CardHeader>
        <CardTitle>{cellId ? fmt(t.capacity.fanTitle, { cell: cellId }) : t.capacity.fanTitle.replace(' {cell}', '')}</CardTitle>
        <CardDescription>
          {d && d.cell_id === cellId && d.growth_pct_month != null
            ? fmt(t.capacity.growthCi, {
                v: fmtNum(d.growth_pct_month, 2),
                lo: fmtNum(d.growth_ci_pct_month[0], 2),
                hi: fmtNum(d.growth_ci_pct_month[1], 2),
              })
            : t.capacity.fanHint}
        </CardDescription>
      </CardHeader>
      <CardContent>
        {!cellId ? (
          <p className="py-10 text-center text-sm text-muted-foreground">{t.capacity.selectCell}</p>
        ) : q.error ? (
          <ErrorState error={q.error} onRetry={() => q.refetch()} />
        ) : !d ? (
          <ChartSkeleton height={340} />
        ) : (
          <FanChart d={d} scenario={withScn ? s.data : undefined} horizon={horizon} />
        )}
      </CardContent>
    </Card>
  )
}

export function ExhaustionMap({ data, selected, onSelect }: { data: CapacityData; selected?: string; onSelect: (id: string) => void }) {
  const H = data.horizon_months
  const points = useMemo<MapPoint[]>(
    () =>
      data.cells
        .filter((c) => c.lat != null && c.lon != null)
        .map((c) => ({
          id: c.cell_id,
          lat: c.lat!,
          lon: c.lon!,
          color: monthsColor(c.months_to_threshold, H),
          radius: 5 + Math.min(9, (c.current_p95_load ?? 0) * 14),
          selected: c.cell_id === selected,
          tooltip: (
            <span>
              <b>{c.cell_id}</b> · {label(t.area, c.area_type)}
              <br />
              {t.capacity.colLoad}: {pctTxt(c.current_p95_load)} · {t.capacity.colMonths}: {fmtMonths(c.months_to_threshold, H)}
            </span>
          ),
        })),
    [data.cells, selected, H],
  )
  const legend = (
    <div className="flex flex-wrap gap-2 text-[11px]">
      {[
        [0, t.capacity.now],
        [3, '≤ 6 mo'],
        [9, '6–12 mo'],
        [H, `≤ ${H} mo`],
        [null, fmtMonths(null, H)],
      ].map(([m, lab]) => (
        <span key={String(lab)} className="inline-flex items-center gap-1">
          <span className="inline-block size-2.5 rounded-full" style={{ background: monthsColor(m as number | null, H) }} />
          {lab}
        </span>
      ))}
    </div>
  )
  return <CellMap points={points} onSelect={onSelect} height={380} legend={legend} />
}

export function AreaTable({ data }: { data: CapacityData }) {
  const H = data.horizon_months
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>{t.capacity.colArea}</TableHead>
          <TableHead className="text-right">{t.capacity.colCells}</TableHead>
          <TableHead className="text-right">{t.capacity.colMedianLoad}</TableHead>
          <TableHead className="text-right">{t.capacity.colMaxLoad}</TableHead>
          <TableHead className="text-right">{t.capacity.colGrowth}</TableHead>
          <TableHead className="text-right">{t.capacity.kpiRisk12}</TableHead>
          <TableHead className="text-right">{t.capacity.colMedianMonths}</TableHead>
          <TableHead className="text-right">{t.capacity.colSeasonal}</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {data.areas.map((a) => {
          const se = data.seasonal_effects_pct[a.area_type] ?? {}
          const sig = (v: number | undefined) => (v == null ? '—' : `${v >= 0 ? '+' : ''}${fmtNum(v, 0)} %`)
          return (
            <TableRow key={a.area_type}>
              <TableCell className="font-medium">{label(t.area, a.area_type)}</TableCell>
              <TableCell className="tabular text-right">{a.n_cells}</TableCell>
              <TableCell className="tabular text-right">{pctTxt(a.median_current_load)}</TableCell>
              <TableCell className="tabular text-right">{pctTxt(a.max_current_load)}</TableCell>
              <TableCell className="tabular text-right">{a.median_growth_pct_month == null ? '—' : `${fmtNum(a.median_growth_pct_month, 2)} %`}</TableCell>
              <TableCell className="tabular text-right">{a.cells_at_risk_12m}</TableCell>
              <TableCell className="tabular text-right">{fmtMonths(a.median_months, H)}</TableCell>
              <TableCell className="tabular text-right text-xs">
                {sig(se.ramadan)} / {sig(se.summer)}
              </TableCell>
            </TableRow>
          )
        })}
      </TableBody>
    </Table>
  )
}
