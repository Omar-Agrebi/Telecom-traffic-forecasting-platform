import { useEffect, useMemo, useState } from 'react'
import { useDatasets } from '@/api/hooks'
import { PageHeader } from '@/components/Layout'
import { Kpi } from '@/components/Kpi'
import { ErrorState, Loading, PageSkeleton } from '@/components/States'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Alert } from '@/components/ui/misc'
import { Select } from '@/components/ui/select'
import { AreaTable, CellFan, CellTable, ExhaustionMap } from '@/features/capacity/ExhaustionPanel'
import { ScenarioControls, ScenarioResults } from '@/features/capacity/ScenarioPanel'
import { DEFAULT_SCENARIO, isNeutral, useCapacity, useScenario, type ScenarioParams } from '@/features/capacity/api'
import { fmtMonths, pctTxt } from '@/features/capacity/utils'
import { fmt, label, t } from '@/i18n'
import { fmtNum } from '@/lib/format'

/** Debounced copy of a value (sliders fire on every step). */
function useDebounced<T>(v: T, ms = 250): T {
  const [d, setD] = useState(v)
  useEffect(() => {
    const id = setTimeout(() => setD(v), ms)
    return () => clearTimeout(id)
  }, [v, ms])
  return d
}

export default function CapacityPage() {
  const ds = useDatasets()
  const ready = ds.data?.filter((d) => d.status === 'ready') ?? []
  const [picked, setPicked] = useState<string>()
  const dsId = picked && ready.some((d) => d.id === picked) ? picked : (ready.find((d) => d.id === 'builtin') ?? ready[0])?.id
  const [thrPct, setThrPct] = useState(80)
  const [horizon, setHorizon] = useState(24)
  const thr = useDebounced(thrPct) / 100
  const [scn, setScn] = useState<Omit<ScenarioParams, 'threshold'>>(DEFAULT_SCENARIO)
  const params = useDebounced<ScenarioParams>(useMemo(() => ({ ...scn, threshold: thr }), [scn, thr]))
  const [sel, setSel] = useState<string>()

  const cap = useCapacity(dsId, thr, horizon)
  const sim = useScenario(dsId, params)
  const data = cap.data
  const selected = sel && data?.cells.some((c) => c.cell_id === sel) ? sel : data?.cells[0]?.cell_id
  const neutral = isNeutral(params)
  const scnRow = sim.data?.cells.find((c) => c.cell_id === selected)

  if (ds.error) return <ErrorState error={ds.error} onRetry={() => ds.refetch()} />
  if (ds.isLoading) return <PageSkeleton />

  const k = data?.kpis
  const s = sim.data?.summary.scenario
  const H = data?.horizon_months ?? horizon
  const scnSub = (v: number | undefined) => (!neutral && v != null ? fmt(t.capacity.scenarioSub, { v }) : undefined)

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        title={t.capacity.title}
        description={t.capacity.intro}
        actions={
          <>
            <Select
              aria-label={t.capacity.dataset}
              value={dsId ?? ''}
              onValueChange={setPicked}
              options={ready.map((d) => ({ value: d.id, label: d.name }))}
              className="w-full sm:w-56"
            />
            <label className="flex items-center gap-2 text-sm">
              <span className="text-muted-foreground">{t.capacity.threshold}</span>
              <input type="range" min={30} max={100} step={5} value={thrPct} onChange={(e) => setThrPct(Number(e.target.value))} className="accent-[#FF7900]" aria-label={t.capacity.threshold} />
              <span className="tabular w-10">{thrPct} %</span>
            </label>
            <Select
              aria-label={t.capacity.horizon}
              value={String(horizon)}
              onValueChange={(v) => setHorizon(Number(v))}
              options={[6, 12, 18, 24, 36].map((n) => ({ value: String(n), label: fmt(t.capacity.months, { n }) }))}
              className="w-32"
            />
          </>
        }
      />

      <details className="rounded-lg border border-border bg-card px-4 py-3 text-sm">
        <summary className="cursor-pointer font-medium">{t.capacity.howTitle}</summary>
        <p className="mt-2 text-muted-foreground">{t.capacity.howBody}</p>
        <p className="mt-2 text-muted-foreground">{t.capacity.weightNote}</p>
        {data && (
          <>
            <div className="mt-2 font-medium">{t.capacity.assumptions}</div>
            <ul className="mt-1 list-disc pl-5 text-muted-foreground">
              {[...data.assumptions, ...data.notes].map((a) => (
                <li key={a}>{a}</li>
              ))}
            </ul>
          </>
        )}
      </details>

      {cap.error && <ErrorState error={cap.error} onRetry={() => cap.refetch()} />}
      {!data && !cap.error && <Loading label={t.capacity.loading} />}

      {data && k && (
        <>
          <div className="grid grid-cols-2 gap-2 lg:grid-cols-5">
            <Kpi label={t.capacity.kpiRisk6} value={String(k.cells_at_risk_6m)} unit={fmt(t.capacity.ofCells, { n: k.n_cells })} help={t.capacity.kpiRiskHelp} sub={scnSub(s?.cells_at_risk_6m) ?? fmt(t.capacity.overNow, { n: k.cells_over_now })} />
            <Kpi label={t.capacity.kpiRisk12} value={String(k.cells_at_risk_12m)} unit={fmt(t.capacity.ofCells, { n: k.n_cells })} help={t.capacity.kpiRiskHelp} sub={scnSub(s?.cells_at_risk_12m)} />
            <Kpi
              label={t.capacity.kpiMedian}
              value={fmtMonths(k.median_months, H)}
              help={t.capacity.kpiMedianHelp}
              sub={k.median_months == null && k.median_months_trend != null ? fmt(t.capacity.trendOnly, { v: fmtMonths(k.median_months_trend, 9999) }) : undefined}
            />
            <Kpi
              label={t.capacity.kpiWorst}
              value={k.worst_cell?.cell_id ?? '—'}
              help={t.capacity.kpiWorstHelp}
              sub={
                k.worst_cell
                  ? `${label(t.area, k.worst_cell.area_type)} · ${pctTxt(k.worst_cell.current_p95_load)} · ${
                      k.worst_cell.months_to_threshold != null ? fmtMonths(k.worst_cell.months_to_threshold, H) : fmt(t.capacity.trendOnly, { v: fmtMonths(k.worst_cell.months_trend, 9999) })
                    }`
                  : undefined
              }
            />
            <Kpi
              label={t.capacity.kpiNetwork}
              value={pctTxt(k.network_p95_load)}
              help={t.capacity.kpiNetworkHelp}
              sub={!neutral && s ? fmt(t.capacity.scenarioSub, { v: pctTxt(s.p95_load_now) }) : fmt(t.capacity.growth, { v: fmtNum(k.median_growth_pct_month, 2) })}
            />
          </div>

          {k.cells_at_risk_horizon === 0 && neutral && <Alert variant="info">{t.capacity.weightNote}</Alert>}

          <div className="grid grid-cols-1 gap-4 xl:grid-cols-5">
            <Card className="xl:col-span-3">
              <CardHeader>
                <CardTitle>{t.capacity.tableTitle}</CardTitle>
                <CardDescription>{t.capacity.tableHint}</CardDescription>
              </CardHeader>
              <CardContent>
                <CellTable data={data} selected={selected} onSelect={setSel} />
              </CardContent>
            </Card>
            <div className="xl:col-span-2">
              <CellFan
                datasetId={dsId!}
                cellId={selected}
                threshold={thr}
                horizon={horizon}
                scenarioFactor={neutral ? undefined : scnRow?.factor}
                scenarioGrowth={neutral ? undefined : params.subscriber_growth_pct_year}
              />
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
            <Card>
              <CardHeader>
                <CardTitle>{t.capacity.mapTitle}</CardTitle>
                <CardDescription>{t.capacity.mapHint}</CardDescription>
              </CardHeader>
              <CardContent>
                <ExhaustionMap data={data} selected={selected} onSelect={setSel} />
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>{t.capacity.areaTitle}</CardTitle>
                <CardDescription>{t.capacity.areaHint}</CardDescription>
              </CardHeader>
              <CardContent>
                <AreaTable data={data} />
              </CardContent>
            </Card>
          </div>

          <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
            <div className="xl:col-span-1">
              <ScenarioControls
                params={{ ...scn, threshold: thr }}
                onChange={(p) => setScn((o) => ({ ...o, ...p }))}
                onReset={() => setScn(DEFAULT_SCENARIO)}
                cells={data.cells.map((c) => c.cell_id).sort()}
                selected={selected}
              />
            </div>
            <div className="xl:col-span-2">
              <ScenarioResults r={sim.data} error={sim.error} onRetry={() => sim.refetch()} onSelect={setSel} selected={selected} />
            </div>
          </div>
        </>
      )}
    </div>
  )
}
