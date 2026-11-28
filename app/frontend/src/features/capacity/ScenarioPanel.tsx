import { useMemo, useState, type ReactNode } from 'react'
import type { EChartsOption } from 'echarts'
import { X } from 'lucide-react'
import { Chart } from '@/components/Chart'
import { ChartSkeleton, ErrorState } from '@/components/States'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Field, Input } from '@/components/ui/input'
import { Alert, Stat } from '@/components/ui/misc'
import { Select } from '@/components/ui/select'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { fmt, label, t } from '@/i18n'
import { fmtInt, fmtNum } from '@/lib/format'
import { cn } from '@/lib/utils'
import type { CapAction, ScenarioParams, ScenarioResult } from './api'
import { fmtMonths, pctTxt } from './utils'

const ACTION_VARIANT: Record<CapAction, 'destructive' | 'warning' | 'info' | 'success'> = {
  small_cell: 'destructive',
  carrier: 'warning',
  steering: 'info',
  ok: 'success',
}

function Range({
  value,
  min,
  max,
  step = 1,
  unit,
  onChange,
  ariaLabel,
}: {
  value: number
  min: number
  max: number
  step?: number
  unit?: string
  onChange: (v: number) => void
  ariaLabel: string
}) {
  return (
    <div className="flex items-center gap-2">
      <input type="range" min={min} max={max} step={step} value={value} onChange={(e) => onChange(Number(e.target.value))} className="min-w-0 flex-1 accent-[#FF7900]" aria-label={ariaLabel} />
      <span className="tabular w-16 shrink-0 text-right text-sm">
        {value > 0 && unit === '%' ? '+' : ''}
        {fmtNum(value, step < 1 ? 1 : 0)}
        {unit ? ` ${unit}` : ''}
      </span>
    </div>
  )
}

/** Select-to-add + removable chips. */
function CellPicker({ value, onChange, cells, selected }: { value: string[]; onChange: (v: string[]) => void; cells: string[]; selected?: string }) {
  const opts = [{ value: '', label: t.capacity.addCell }, ...cells.filter((c) => !value.includes(c)).map((c) => ({ value: c, label: c }))]
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex gap-2">
        <Select className="flex-1" value="" options={opts} onValueChange={(v) => v && onChange([...value, v])} aria-label={t.capacity.addCell} />
        {selected && !value.includes(selected) && (
          <Button size="sm" variant="outline" className="h-9" onClick={() => onChange([...value, selected])}>
            {t.capacity.addSelected}
          </Button>
        )}
      </div>
      {value.length > 0 && (
        <div className="flex flex-wrap gap-1">
          {value.map((c) => (
            <Badge key={c} variant="outline" className="gap-1 pr-1">
              {c}
              <button type="button" className="cursor-pointer rounded-full p-0.5 hover:bg-accent" aria-label={fmt(t.capacity.removeCell, { cell: c })} onClick={() => onChange(value.filter((x) => x !== c))}>
                <X className="size-3" />
              </button>
            </Badge>
          ))}
        </div>
      )}
    </div>
  )
}

export function ScenarioControls({
  params,
  onChange,
  onReset,
  cells,
  selected,
}: {
  params: ScenarioParams
  onChange: (p: Partial<ScenarioParams>) => void
  onReset: () => void
  cells: string[]
  selected?: string
}) {
  return (
    <Card>
      <CardHeader className="flex flex-row items-start justify-between gap-2">
        <div>
          <CardTitle>{t.capacity.scenarioTitle}</CardTitle>
          <CardDescription>{t.capacity.scenarioHint}</CardDescription>
        </div>
        <Button size="sm" variant="outline" onClick={onReset}>
          {t.capacity.reset}
        </Button>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <Field label={t.capacity.planHorizon}>
          <Select
            value={String(params.horizon_months)}
            onValueChange={(v) => onChange({ horizon_months: Number(v) })}
            options={[6, 12, 18, 24, 36].map((n) => ({ value: String(n), label: fmt(t.capacity.months, { n }) }))}
          />
        </Field>
        <Field label={t.capacity.weight} hint={t.capacity.weightHint}>
          <div className="flex items-center gap-2">
            <Input
              type="number"
              min={0.1}
              max={1000}
              step={0.5}
              value={params.subscriber_weight}
              onChange={(e) => {
                const v = Number(e.target.value)
                if (Number.isFinite(v) && v > 0) onChange({ subscriber_weight: v })
              }}
              className="w-24"
              aria-label={t.capacity.weight}
            />
            {[1, 2, 5, 10, 20].map((w) => (
              <Button key={w} size="sm" variant={params.subscriber_weight === w ? 'default' : 'outline'} onClick={() => onChange({ subscriber_weight: w })}>
                ×{w}
              </Button>
            ))}
          </div>
        </Field>
        <Field label={t.capacity.subGrowth} hint={t.capacity.subGrowthHint}>
          <Range value={params.subscriber_growth_pct_year} min={-20} max={100} unit="%" onChange={(v) => onChange({ subscriber_growth_pct_year: v })} ariaLabel={t.capacity.subGrowth} />
        </Field>
        <Field label={t.capacity.eventUplift} hint={t.capacity.eventUpliftHint}>
          <Range value={params.event_uplift_pct} min={0} max={150} step={5} unit="%" onChange={(v) => onChange({ event_uplift_pct: v })} ariaLabel={t.capacity.eventUplift} />
        </Field>
        <Field label={t.capacity.eventCells}>
          <CellPicker value={params.event_cells} onChange={(v) => onChange({ event_cells: v })} cells={cells} selected={selected} />
        </Field>
        <Field label={t.capacity.weatherUplift} hint={t.capacity.weatherUpliftHint}>
          <Range value={params.weather_uplift_pct} min={0} max={30} unit="%" onChange={(v) => onChange({ weather_uplift_pct: v })} ariaLabel={t.capacity.weatherUplift} />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label={t.capacity.extraBw} hint={t.capacity.extraBwHint}>
            <Select
              value={String(params.extra_bandwidth_mhz)}
              onValueChange={(v) => onChange({ extra_bandwidth_mhz: Number(v), upgrade_mode: Number(v) > 0 && params.upgrade_mode === 'none' ? 'at_risk' : params.upgrade_mode })}
              options={[0, 5, 10, 15, 20].map((n) => ({ value: String(n), label: n ? `+${n} MHz` : '—' }))}
            />
          </Field>
          <Field label={t.capacity.upgradeMode}>
            <Select
              value={params.upgrade_mode}
              onValueChange={(v) => onChange({ upgrade_mode: v as ScenarioParams['upgrade_mode'] })}
              options={Object.entries(t.capacity.upgradeModes).map(([value, lab]) => ({ value, label: lab }))}
            />
          </Field>
        </div>
        {params.upgrade_mode === 'selected' && (
          <Field label={t.capacity.upgradeCells}>
            <CellPicker value={params.upgrade_cells} onChange={(v) => onChange({ upgrade_cells: v })} cells={cells} selected={selected} />
          </Field>
        )}
        <p className="rounded-md bg-muted px-3 py-2 text-xs text-muted-foreground">{t.capacity.weightNote}</p>
      </CardContent>
    </Card>
  )
}

function distOption(r: ScenarioResult): EChartsOption {
  const d = r.distribution
  const labels = d.bins.map((b, i) => (i === d.bins.length - 1 ? `≥${Math.round(b * 100)}` : `${Math.round(b * 100)}`))
  const thrIdx = Math.floor(r.params.threshold / d.step)
  return {
    legend: { top: 0 },
    tooltip: { trigger: 'axis' },
    grid: { left: 40, right: 16, top: 36, bottom: 44 },
    xAxis: { type: 'category', data: labels, name: '%', nameLocation: 'middle', nameGap: 28 },
    yAxis: { type: 'value', name: t.capacity.distCells, minInterval: 1 },
    series: [
      {
        name: t.capacity.distBase,
        type: 'bar',
        data: d.base_now,
        itemStyle: { color: '#9d9da6' },
        markLine: { silent: true, symbol: 'none', data: [{ xAxis: thrIdx, label: { formatter: t.capacity.thresholdLine } }], lineStyle: { color: '#D92D20', type: 'dashed' } },
      },
      { name: t.capacity.distScnNow, type: 'bar', data: d.scenario_now, itemStyle: { color: '#2463C9' } },
      { name: t.capacity.distScnPeak, type: 'bar', data: d.scenario_peak_horizon, itemStyle: { color: '#FF7900' } },
    ],
  }
}

function Compare({ label: lab, base, scn, hint }: { label: string; base: ReactNode; scn: ReactNode; hint?: ReactNode }) {
  return <Stat label={lab} value={scn} hint={hint ?? fmt(t.capacity.baseVs, { v: String(base) })} />
}

export function ScenarioResults({ r, error, onRetry, onSelect, selected }: { r?: ScenarioResult; error: unknown; onRetry: () => void; onSelect: (id: string) => void; selected?: string }) {
  const [showOk, setShowOk] = useState(false)
  const opt = useMemo(() => (r ? distOption(r) : null), [r])
  if (error) return <ErrorState error={error} onRetry={onRetry} />
  if (!r || !opt) return <ChartSkeleton height={420} />
  const { base, scenario } = r.summary
  const H = r.params.horizon_months
  const rows = showOk ? r.cells : r.cells.filter((c) => c.action !== 'ok')
  return (
    <div className="flex flex-col gap-4">
      {r.unknown_cells.length > 0 && <Alert variant="warning">{fmt(t.capacity.unknownCells, { cells: r.unknown_cells.join(', ') })}</Alert>}
      <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">
        <Compare label={t.capacity.sumOverNow} base={base.cells_over_now} scn={scenario.cells_over_now} />
        <Compare label={t.capacity.sumOverHorizon} base={base.cells_over_horizon} scn={scenario.cells_over_horizon} />
        <Stat label={t.capacity.sumNeedUpgrade} value={r.summary.cells_needing_upgrade} hint={(['small_cell', 'carrier', 'steering'] as CapAction[]).map((a) => `${r.actions[a]} ${label(t.capacity.action, a).toLowerCase()}`).join(' · ')} />
        <Stat label={t.capacity.sumAdded} value={`${fmtInt(r.summary.added_capacity_mbps)} Mbps`} hint={`${r.summary.cells_upgraded} ${t.common.cells}`} />
      </div>
      <Card>
        <CardHeader>
          <CardTitle>{t.capacity.distTitle}</CardTitle>
          <CardDescription>{t.capacity.distHint}</CardDescription>
        </CardHeader>
        <CardContent>
          <Chart option={opt} height={260} />
        </CardContent>
      </Card>
      <Card>
        <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-2">
          <div>
            <CardTitle>{t.capacity.actionsTitle}</CardTitle>
            <CardDescription>{t.capacity.actionsHint}</CardDescription>
          </div>
          <Checkbox checked={showOk} onCheckedChange={setShowOk} label={t.capacity.showOk} />
        </CardHeader>
        <CardContent>
          {rows.length === 0 ? (
            <p className="py-6 text-center text-sm text-muted-foreground">{t.capacity.noActions}</p>
          ) : (
            <div className="max-h-[420px] overflow-auto">
              <Table>
                <TableHeader className="sticky top-0 z-10 bg-card">
                  <TableRow>
                    <TableHead>{t.capacity.colCell}</TableHead>
                    <TableHead>{t.capacity.colAction}</TableHead>
                    <TableHead className="text-right">{t.capacity.colWhen}</TableHead>
                    <TableHead className="text-right">{t.capacity.colScnNow}</TableHead>
                    <TableHead className="text-right">{t.capacity.colScnPeak}</TableHead>
                    <TableHead>{t.capacity.colDetail}</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {rows.map((c) => (
                    <TableRow key={c.cell_id} onClick={() => onSelect(c.cell_id)} className={cn('cursor-pointer', selected === c.cell_id && 'bg-primary-soft')}>
                      <TableCell className="font-medium">
                        {c.cell_id}
                        <div className="text-xs font-normal text-muted-foreground">
                          {label(t.area, c.area_type)} · {t.capacity.colBand} {c.band}
                          {c.upgraded && ` · ${fmtInt(c.capacity_mbps)}→${fmtInt(c.capacity_after_mbps)} Mbps`}
                        </div>
                      </TableCell>
                      <TableCell>
                        <Badge variant={ACTION_VARIANT[c.action]}>{label(t.capacity.action, c.action)}</Badge>
                      </TableCell>
                      <TableCell className="tabular text-right">{fmtMonths(c.months_to_threshold, H)}</TableCell>
                      <TableCell className="tabular text-right">{pctTxt(c.scenario_now)}</TableCell>
                      <TableCell className="tabular text-right">{pctTxt(c.scenario_peak_horizon)}</TableCell>
                      <TableCell className="min-w-64 text-xs text-muted-foreground">{c.detail}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          )}
          <details className="mt-3 text-xs text-muted-foreground">
            <summary className="cursor-pointer font-medium">{t.capacity.rulesTitle}</summary>
            <ul className="mt-1 list-disc pl-5">
              {r.rules.map((x) => (
                <li key={x}>{x}</li>
              ))}
            </ul>
          </details>
        </CardContent>
      </Card>
    </div>
  )
}
