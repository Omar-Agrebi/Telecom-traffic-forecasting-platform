import { useEffect, useMemo, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { Download, FileText, Play, Square } from 'lucide-react'
import { apiUrl } from '@/api/client'
import {
  useCancelForecast,
  useCells,
  useCreateForecast,
  useDatasets,
  useExperiments,
  useForecastAlerts,
  useForecastJob,
  useForecastJobs,
  useForecastPoints,
  useModels,
} from '@/api/hooks'
import type { AlertRow, ForecastConfig, ForecastJob, Freq } from '@/api/types'
import { PageHeader } from '@/components/Layout'
import { CellMap, LoadLegend } from '@/components/CellMap'
import { ForecastChart } from '@/components/ForecastChart'
import { ChartSkeleton, Empty, ErrorState, PageSkeleton, RowsSkeleton } from '@/components/States'
import { RiskHeatmap, type RiskMetric } from '@/components/RiskHeatmap'
import { ModelName, StatusBadge } from '@/components/common'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { buttonVariants } from '@/components/ui/variants'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Switch } from '@/components/ui/checkbox'
import { Field, Input } from '@/components/ui/input'
import { Alert, Progress, Stat } from '@/components/ui/misc'
import { Select } from '@/components/ui/select'
import { SortableHead, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { fmt, label, t } from '@/i18n'
import { computeAlerts, severity, type CellAlert, type Severity } from '@/lib/alerts'
import { toast } from '@/lib/toast'
import { loadColor } from '@/lib/chart'
import { errorMessage } from '@/lib/errors'
import { FREQ_SECONDS, fmtNum, fmtPct, fmtTs } from '@/lib/format'
import { cn, sortRows, type SortDir } from '@/lib/utils'

const AUTO = '__auto__'

interface FormState {
  dataset_id: string
  model: string
  experiment_id: string
  freq: Freq
  horizon: number
  thresholdPct: number
  cutoff: string
  n_cells: string
  preset: 'fast' | 'standard'
  use_covariates: boolean
  weather: 'auto' | 'forecast_api' | 'simulated'
}

/** Form values that reproduce a submitted job (so the form always shows what the result was made with). */
function formFromConfig(c: ForecastConfig & { model_chosen_automatically?: boolean }, fallback: FormState): FormState {
  const base = (c.model ?? '').replace(/\+cov$/, '')
  return {
    dataset_id: c.dataset_id ?? fallback.dataset_id,
    model: c.model_chosen_automatically || !c.model ? AUTO : c.model.endsWith('+cov') ? c.model : base,
    experiment_id: c.experiment_id ?? '',
    freq: c.freq ?? fallback.freq,
    horizon: c.horizon ?? fallback.horizon,
    thresholdPct: Math.round((c.threshold_pct ?? 0.8) * 100),
    cutoff: c.cutoff ? String(c.cutoff).slice(0, 16) : '',
    n_cells: c.n_cells ? String(c.n_cells) : '',
    preset: c.preset ?? fallback.preset,
    use_covariates: c.use_covariates ?? fallback.use_covariates,
    weather: c.weather ?? fallback.weather,
  }
}

function NewForecastForm({ onCreated, source }: { onCreated: (j: ForecastJob) => void; source?: ForecastJob }) {
  const [params] = useSearchParams()
  const datasets = useDatasets()
  const models = useModels()
  const exps = useExperiments()
  const create = useCreateForecast()
  const [f, setF] = useState<FormState>({
    dataset_id: 'builtin',
    model: params.get('model') ?? AUTO,
    experiment_id: params.get('experiment') ?? '',
    freq: 'h' as Freq,
    horizon: 24,
    thresholdPct: 80,
    cutoff: '',
    n_cells: '',
    preset: 'standard' as 'fast' | 'standard',
    use_covariates: true,
    weather: 'auto' as 'auto' | 'forecast_api' | 'simulated',
  })
  // Keep the form in sync with the job being shown (after submit, on reload and when picking a previous forecast).
  const [syncedId, setSyncedId] = useState<string>()
  if (source && source.id !== syncedId) {
    setSyncedId(source.id)
    setF(formFromConfig(source.config as ForecastConfig, f))
  }
  const set = (p: Partial<FormState>) => setF((o) => ({ ...o, ...p }))
  const finished = (exps.data ?? []).filter((e) => e.status === 'done' && e.dataset_id === f.dataset_id)
  const latest = finished[0]

  const modelOptions = [
    { value: AUTO, label: `${t.forecast.autoModel}${latest?.best_model ? `: ${latest.best_model}` : ''}` },
    ...(models.data ?? [])
      .filter((m) => m.available)
      .flatMap((m) => [
        { value: m.name, label: m.label },
        ...(m.supports_exog ? [{ value: `${m.name}+cov`, label: `${m.label} + covariates` }] : []),
      ]),
  ]

  const submit = () => {
    const cfg: ForecastConfig = {
      dataset_id: f.dataset_id,
      model: f.model === AUTO ? null : f.model,
      experiment_id: f.experiment_id || null,
      freq: f.freq,
      horizon: f.horizon,
      threshold_pct: f.thresholdPct / 100,
      cutoff: f.cutoff ? f.cutoff.replace(' ', 'T') : null,
      n_cells: f.n_cells ? Number(f.n_cells) : null,
      preset: f.preset,
      use_covariates: f.use_covariates,
      weather: f.weather,
    }
    create.mutate(cfg, {
      onSuccess: (j) => {
        toast.success(t.ux.forecastQueued)
        onCreated(j)
      },
    })
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t.forecast.run}</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <Field label={t.common.dataset}>
          <Select
            value={f.dataset_id}
            onValueChange={(v) => set({ dataset_id: v, experiment_id: '' })}
            options={(datasets.data ?? []).filter((d) => d.status === 'ready').map((d) => ({ value: d.id, label: d.name }))}
          />
        </Field>
        <Field label={t.forecast.model}>
          <Select value={f.model} onValueChange={(v) => set({ model: v })} options={modelOptions} />
        </Field>
        <Field label={t.nav.experiments}>
          <Select
            value={f.experiment_id}
            onValueChange={(v) => set({ experiment_id: v })}
            options={[{ value: '', label: '—' }, ...finished.map((e) => ({ value: e.id, label: `${e.name} (${e.best_model ?? '?'})` }))]}
          />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label={t.common.frequency}>
            <Select
              value={f.freq}
              onValueChange={(v) => set({ freq: v as Freq, horizon: v === 'D' ? 7 : v === '15min' ? 96 : 24 })}
              options={(['15min', 'h', 'D'] as Freq[]).map((x) => ({ value: x, label: label(t.freq, x) }))}
            />
          </Field>
          <Field label={t.forecast.horizon}>
            <Input type="number" min={1} value={f.horizon} onChange={(e) => set({ horizon: Number(e.target.value) })} aria-invalid={f.horizon < 1} />
          </Field>
          <Field label={`${t.forecast.threshold} (%)`}>
            <Input type="number" min={1} max={200} value={f.thresholdPct} onChange={(e) => set({ thresholdPct: Number(e.target.value) })} />
          </Field>
          <Field label={t.forecast.cellsLimit}>
            <Input type="number" min={1} value={f.n_cells} onChange={(e) => set({ n_cells: e.target.value })} />
          </Field>
          <Field label={t.wizard.paramPreset}>
            <Select
              value={f.preset}
              onValueChange={(v) => set({ preset: v as 'fast' | 'standard' })}
              options={[
                { value: 'fast', label: t.wizard.fast },
                { value: 'standard', label: t.wizard.standard },
              ]}
            />
          </Field>
          <Field label={t.forecast.weather}>
            <Select
              value={f.weather}
              onValueChange={(v) => set({ weather: v as typeof f.weather })}
              options={[
                { value: 'auto', label: t.forecast.weatherAuto },
                { value: 'forecast_api', label: t.forecast.weatherApi },
                { value: 'simulated', label: t.forecast.weatherSim },
              ]}
            />
          </Field>
        </div>
        <Field label={t.forecast.cutoff} hint={t.forecast.cutoffHint}>
          <Input type="datetime-local" step={3600} value={f.cutoff} onChange={(e) => set({ cutoff: e.target.value })} />
        </Field>
        <Switch checked={f.use_covariates} onCheckedChange={(v) => set({ use_covariates: v })} label={t.wizard.useCov} />
        {create.error && <Alert variant="destructive" title={t.common.error}>{errorMessage(create.error)}</Alert>}
        {source && <p className="text-xs text-muted-foreground">{t.ux.formShowsJob}</p>}
        <Button onClick={submit} disabled={create.isPending || f.horizon < 1}>
          <Play /> {t.forecast.run}
        </Button>
      </CardContent>
    </Card>
  )
}

type SortKey = 'cell_id' | 'area_type' | 'first_crossing' | 'hours_over' | 'peak_time' | 'peak_load_p50' | 'peak_load_p90' | 'prob_exceed'

const SEV_VARIANT: Record<Severity, 'destructive' | 'warning' | 'info' | 'success'> = { critical: 'destructive', warning: 'warning', watch: 'info', ok: 'success' }

function SeverityBadge({ sev }: { sev: Severity }) {
  return <Badge variant={SEV_VARIANT[sev]}>{label(t.ux.sev, sev)}</Badge>
}

function AlertTable({ rows, selected, onSelect, thr }: { rows: CellAlert[]; selected?: string; onSelect: (id: string) => void; thr: number }) {
  const [sort, setSort] = useState<{ k: SortKey; d: SortDir } | null>(null)
  const sorted = useMemo(() => (sort ? sortRows(rows, (r) => r[sort.k], sort.d) : rows), [rows, sort])
  const head = (k: SortKey, l: string, cls = 'text-right') => (
    <SortableHead label={l} className={cls} active={sort?.k === k} dir={sort?.d ?? 'desc'} onSort={() => setSort((s) => ({ k, d: s?.k === k && s.d === 'desc' ? 'asc' : 'desc' }))} />
  )
  return (
    <div className="max-h-[460px] overflow-y-auto">
      <Table>
        <TableHeader className="sticky top-0 bg-card">
          <TableRow>
            {head('cell_id', t.common.cell, 'text-left')}
            <TableHead>{t.ux.severity}</TableHead>
            {head('area_type', t.data.byArea, 'text-left')}
            {head('first_crossing', t.forecast.firstCrossing, 'text-left')}
            {head('hours_over', t.forecast.hoursOver)}
            {head('peak_time', t.forecast.peakTime, 'text-left')}
            {head('peak_load_p50', t.forecast.peakP50)}
            {head('peak_load_p90', t.forecast.peakP90)}
            {head('prob_exceed', t.forecast.prob)}
          </TableRow>
        </TableHeader>
        <TableBody>
          {sorted.map((r) => (
            <TableRow key={r.cell_id} onClick={() => onSelect(r.cell_id)} className={cn('cursor-pointer', r.cell_id === selected && 'bg-primary-soft', r.alert && 'font-medium')}>
              <TableCell>
                <button type="button" onClick={(e) => { e.stopPropagation(); onSelect(r.cell_id) }} className="cursor-pointer rounded font-medium hover:underline">
                  {r.cell_id}
                </button>
              </TableCell>
              <TableCell>
                <SeverityBadge sev={severity(r, thr)} />
              </TableCell>
              <TableCell>{label(t.area, r.area_type)}</TableCell>
              <TableCell className="tabular whitespace-nowrap">{r.first_crossing ? fmtTs(r.first_crossing) : '—'}</TableCell>
              <TableCell className="tabular text-right">{r.hours_over}</TableCell>
              <TableCell className="tabular whitespace-nowrap">{fmtTs(r.peak_time)}</TableCell>
              <TableCell className="tabular text-right">{fmtPct(r.peak_load_p50)}</TableCell>
              <TableCell className="tabular text-right">
                <span className="inline-flex items-center gap-1.5">
                  <span className="size-2 rounded-full" style={{ background: loadColor(r.peak_load_p90) }} />
                  {fmtPct(r.peak_load_p90)}
                </span>
              </TableCell>
              <TableCell className="tabular text-right">{fmtPct(r.prob_exceed)}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  )
}

/** MB -> readable MB / GB / TB (decimal, as operators report volumes). */
function fmtVolume(mb: number): string {
  if (mb >= 1e6) return `${fmtNum(mb / 1e6, 2)} TB`
  if (mb >= 1e3) return `${fmtNum(mb / 1e3, 1)} GB`
  return `${fmtNum(mb, 0)} MB`
}

function ForecastResults({ job }: { job: ForecastJob }) {
  const cfgThr = Number((job.config as { threshold_pct?: number }).threshold_pct ?? 0.8)
  const [thrPct, setThrPct] = useState(Math.round(cfgThr * 100))
  const [alertsOnly, setAlertsOnly] = useState(false)
  const [cell, setCell] = useState<string>()
  const [unit, setUnit] = useState<'load' | 'traffic'>('load')
  const [metricSel, setMetric] = useState<RiskMetric | null>(null)
  const [topN, setTopN] = useState('30')
  const ready = job.status === 'done' || !!job.has_results
  const points = useForecastPoints(job.id, undefined, ready)
  const alertsQ = useForecastAlerts(job.id, ready)
  const cellsQ = useCells(job.dataset_id)
  const thr = thrPct / 100

  const base = useMemo(() => {
    const m = new Map<string, AlertRow>()
    for (const c of cellsQ.data?.cells ?? []) m.set(c.cell_id, { cell_id: c.cell_id, area_type: c.area_type, band: c.band, capacity_mbps: c.capacity_mbps, lat: c.lat, lon: c.lon } as AlertRow)
    for (const a of alertsQ.data ?? []) m.set(a.cell_id, { ...m.get(a.cell_id), ...a })
    return m
  }, [cellsQ.data, alertsQ.data])
  const rows = useMemo(() => (points.data ? computeAlerts(points.data, thr, base) : []), [points.data, thr, base])
  const nAlerts = rows.filter((r) => r.alert).length
  // With no cell over the threshold, P(exceed) is ~0 everywhere: show the P90 load instead unless the user picked a view.
  const metric: RiskMetric = metricSel ?? (nAlerts ? 'prob' : 'p90')
  const shown = alertsOnly ? rows.filter((r) => r.alert) : rows
  const selected = cell ?? rows[0]?.cell_id
  const heatCells = useMemo(() => {
    const ranked = rows.slice().sort((a, b) => Number(b.alert) - Number(a.alert) || b.prob_exceed - a.prob_exceed || b.peak_load_p90 - a.peak_load_p90)
    return (topN === 'all' ? ranked : ranked.slice(0, Number(topN))).map((r) => r.cell_id)
  }, [rows, topN])
  const heatPoints = useMemo(() => {
    const keep = new Set(heatCells)
    return (points.data ?? []).filter((p) => keep.has(p.unique_id))
  }, [points.data, heatCells])

  const kpi = useMemo(() => {
    const pts = points.data ?? []
    const byTs = new Map<string, number>()
    let band = 0
    let mid = 0
    for (const p of pts) {
      if (p.p50 != null) byTs.set(p.ds, (byTs.get(p.ds) ?? 0) + p.p50)
      if (p.p10 != null && p.p90 != null && p.p50 != null) {
        band += p.p90 - p.p10
        mid += Math.abs(p.p50)
      }
    }
    let peakTs = ''
    let peakVal = -Infinity
    for (const [ds, v] of byTs) {
      if (v > peakVal) {
        peakTs = ds
        peakVal = v
      }
    }
    const top = rows.reduce<CellAlert | null>((m, r) => (!m || r.peak_load_p90 > m.peak_load_p90 ? r : m), null)
    return { peakTs, peakVal: Number.isFinite(peakVal) ? peakVal : null, top, uncertainty: mid > 0 ? band / mid : null }
  }, [points.data, rows])

  const maxPeak = Math.max(thr, ...rows.map((r) => (Number.isFinite(r.peak_load_p90) ? r.peak_load_p90 : 0)))

  const chart = useMemo(() => {
    if (!points.data || !selected) return null
    const pts = points.data.filter((p) => p.unique_id === selected).sort((a, b) => (a.ds < b.ds ? -1 : 1))
    const cap = base.get(selected)?.capacity_mbps
    const freq = (job.config as { freq?: string }).freq ?? 'h'
    const toLoad = (v: number | null | undefined) => (v == null || !cap ? null : (v * 8) / (cap * (FREQ_SECONDS[freq] ?? 3600)))
    const ds = pts.map((p) => p.ds)
    const hasY = pts.some((p) => p.y != null)
    if (unit === 'load')
      return {
        models: [{ name: job.model ?? 'model', ds, p10: pts.map((p) => p.load_p10 ?? null), p50: pts.map((p) => p.load_p50 ?? null), p90: pts.map((p) => p.load_p90 ?? null) }],
        actual: hasY ? { timestamp: ds, y: pts.map((p) => toLoad(p.y)) } : undefined,
      }
    return {
      models: [{ name: job.model ?? 'model', ds, p10: pts.map((p) => p.p10), p50: pts.map((p) => p.p50), p90: pts.map((p) => p.p90) }],
      actual: hasY ? { timestamp: ds, y: pts.map((p) => p.y ?? null) } : undefined,
    }
  }, [points.data, selected, unit, base, job])

  const mapPoints = rows
    .filter((r) => r.lat != null && r.lon != null)
    .map((r) => ({
      id: r.cell_id,
      lat: r.lat!,
      lon: r.lon!,
      color: loadColor(r.peak_load_p90, maxPeak),
      radius: r.alert ? 10 : 7,
      selected: r.cell_id === selected,
      tooltip: (
        <div className="text-xs">
          <b>{r.cell_id}</b> · {label(t.area, r.area_type)}
          <br />
          {t.forecast.peakP90}: {fmtPct(r.peak_load_p90)} ({fmtTs(r.peak_time)})
          <br />
          {t.forecast.prob}: {fmtPct(r.prob_exceed)}
        </div>
      ),
    }))

  if (!ready) return null
  if (points.isLoading)
    return (
      <div className="flex flex-col gap-4" aria-busy="true">
        <div className="grid grid-cols-2 gap-2 md:grid-cols-5">
          {[0, 1, 2, 3, 4].map((i) => (
            <ChartSkeleton key={i} height={84} />
          ))}
        </div>
        <ChartSkeleton height={360} />
      </div>
    )
  if (points.error) return <ErrorState error={points.error} onRetry={() => points.refetch()} />

  return (
    <div className="flex flex-col gap-4">
      <div className="grid grid-cols-2 gap-2 xl:grid-cols-4">
        <Stat
          label={t.ux.kpiPeakTraffic}
          value={kpi.peakVal != null ? fmtVolume(kpi.peakVal) : '—'}
          hint={kpi.peakTs ? `${t.ux.kpiAt} ${fmtTs(kpi.peakTs)} · ${t.ux.kpiAllCells}` : undefined}
        />
        <Stat
          label={t.ux.kpiPeakLoad}
          value={<span style={{ color: kpi.top ? loadColor(kpi.top.peak_load_p90, Math.max(thr, 0.01)) : undefined }}>{kpi.top ? fmtPct(kpi.top.peak_load_p90) : '—'}</span>}
          hint={kpi.top ? `${kpi.top.cell_id} · ${fmtTs(kpi.top.peak_time)}` : undefined}
        />
        <Stat
          label={fmt(t.ux.kpiAtRisk, { thr: thrPct })}
          value={
            <span className={nAlerts ? 'text-destructive' : 'text-success'}>
              {nAlerts} <span className="text-sm font-normal text-muted-foreground">/ {rows.length}</span>
            </span>
          }
          hint={t.ux.kpiAtRiskHint}
        />
        <Stat label={t.ux.kpiUncertainty} value={kpi.uncertainty != null ? fmtPct(kpi.uncertainty, 0) : '—'} hint={t.ux.kpiUncertaintyHint} />
      </div>
      <Card>
        <CardContent className="flex flex-wrap items-end gap-4 pt-4">
          <Field label={`${t.forecast.threshold}: ${thrPct} %`} className="w-full sm:w-72" hint={thrPct !== Math.round(cfgThr * 100) ? fmt(t.forecast.whatIf, { thr: Math.round(cfgThr * 100) }) : undefined}>
            <input type="range" min={1} max={120} value={thrPct} onChange={(e) => setThrPct(Number(e.target.value))} className="accent-[#FF7900]" aria-label={t.forecast.threshold} />
          </Field>
          <Badge variant={nAlerts ? 'destructive' : 'success'} className="mb-2 text-sm">
            {fmt(t.forecast.nAlerts, { n: nAlerts })}
          </Badge>
          <Switch checked={alertsOnly} onCheckedChange={setAlertsOnly} label={t.forecast.alertsOnly} />
          <div className="ml-auto flex flex-wrap gap-2">
            <a href={apiUrl(`/forecasts/${job.id}/export`)} download className={buttonVariants({ variant: 'outline', size: 'sm' })}>
              <Download /> {t.forecast.exportCsv}
            </a>
            <a href={apiUrl(`/forecasts/${job.id}/export`, { format: 'html' })} download className={buttonVariants({ variant: 'outline', size: 'sm' })}>
              <FileText /> {t.ux.exportHtml}
            </a>
          </div>
        </CardContent>
      </Card>
      {!nAlerts && (
        <Alert variant="success" title={t.forecast.noAlerts}>
          {fmt(t.forecast.noAlertsHint, { peak: fmtPct(Math.max(...rows.map((r) => r.peak_load_p90).filter(Number.isFinite), 0)), thr: `${thrPct} %` })}
        </Alert>
      )}
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle>{t.ux.riskTitle}</CardTitle>
              <CardDescription>{t.ux.riskDesc}</CardDescription>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Tabs value={metric} onValueChange={(v) => setMetric(v as RiskMetric)}>
                <TabsList>
                  <TabsTrigger value="prob">{t.forecast.prob}</TabsTrigger>
                  <TabsTrigger value="p90">{t.forecast.peakP90}</TabsTrigger>
                </TabsList>
              </Tabs>
              <Select
                value={topN}
                onValueChange={setTopN}
                options={[
                  { value: '15', label: fmt(t.ux.topN, { n: 15 }) },
                  { value: '30', label: fmt(t.ux.topN, { n: 30 }) },
                  { value: '60', label: fmt(t.ux.topN, { n: 60 }) },
                  { value: 'all', label: t.ux.allCells },
                ]}
              />
            </div>
          </div>
        </CardHeader>
        <CardContent>
          {heatPoints.length ? <RiskHeatmap points={heatPoints} cells={heatCells} thr={thr} metric={metric} selected={selected} onSelect={setCell} /> : <Empty>{t.common.empty}</Empty>}
        </CardContent>
      </Card>
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>{t.forecast.map}</CardTitle>
          </CardHeader>
          <CardContent>
            {mapPoints.length ? (
              <CellMap points={mapPoints} onSelect={setCell} height={460} legend={<LoadLegend label={t.forecast.peakP90} max={maxPeak} />} />
            ) : (
              <Empty>{t.data.noCoords}</Empty>
            )}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>{t.forecast.alerts}</CardTitle>
            <CardDescription>{t.forecast.pickCell}</CardDescription>
          </CardHeader>
          <CardContent className="p-0">{shown.length ? <AlertTable rows={shown} selected={selected} onSelect={setCell} thr={thr} /> : <Empty className="m-4">{t.forecast.noAlerts}</Empty>}</CardContent>
        </Card>
      </div>
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <CardTitle>{fmt(t.forecast.chart, { cell: selected ?? '—' })}</CardTitle>
            <Tabs value={unit} onValueChange={(v) => setUnit(v as 'load' | 'traffic')}>
              <TabsList>
                <TabsTrigger value="load">{t.forecast.load}</TabsTrigger>
                <TabsTrigger value="traffic">{t.forecast.traffic}</TabsTrigger>
              </TabsList>
            </Tabs>
          </div>
        </CardHeader>
        <CardContent>
          {!chart ? (
            <ChartSkeleton height={360} />
          ) : (
            <ForecastChart
              models={chart.models}
              actual={chart.actual}
              yName={unit === 'load' ? t.forecast.load : String((job.config as { target?: string }).target ?? 'traffic_mb')}
              threshold={unit === 'load' ? { value: thr, label: `${t.forecast.thresholdLine} ${thrPct} %` } : undefined}
              valueFormatter={unit === 'load' ? (v) => fmtPct(v, 1) : (v) => fmtNum(v)}
            />
          )}
        </CardContent>
      </Card>
    </div>
  )
}

function JobView({ id }: { id: string }) {
  const job = useForecastJob(id)
  const cancel = useCancelForecast()
  if (job.isLoading) return <PageSkeleton />
  if (job.error || !job.data) return <ErrorState error={job.error} onRetry={() => job.refetch()} />
  const j = job.data
  const s = j.summary ?? {}
  const running = j.status === 'queued' || j.status === 'running'
  return (
    <div className="flex flex-col gap-4">
      <div className="grid grid-cols-2 gap-2 md:grid-cols-3 xl:grid-cols-6">
        <Stat label={t.common.status} value={<StatusBadge status={j.status} title={j.error} />} hint={j.id} />
        <Stat label={t.forecast.model} value={<ModelName name={s.model ?? j.model ?? '—'} />} hint={s.model_chosen_automatically ? t.forecast.autoModel : undefined} />
        <Stat label={t.forecast.origin} value={s.origin ? fmtTs(s.origin) : '—'} hint={s.train_window} />
        <Stat label={t.common.horizon} value={s.horizon ?? (j.config.horizon as number | undefined) ?? '—'} hint={label(t.freq, String(s.freq ?? j.config.freq ?? 'h'))} />
        <Stat label={t.forecast.weather} value={<span className="text-sm">{s.weather_source ?? '—'}</span>} />
        <Stat label={t.common.runtime} value={s.runtime_sec != null ? `${fmtNum(s.runtime_sec, 1)} s` : '—'} hint={s.n_cells != null ? `${s.n_cells} ${t.common.cells}` : undefined} />
      </div>
      {running && (
        <Card>
          <CardContent className="flex flex-col gap-3 pt-4">
            <div className="flex items-center justify-between gap-2">
              <div className="flex-1">
                <p className="mb-2 text-sm text-muted-foreground">{j.status === 'queued' ? t.run.queuedHint : t.forecast.running}</p>
                <Progress value={j.status === 'queued' ? 0 : 100} className="animate-pulse" />
              </div>
              <Button size="sm" variant="destructive" disabled={cancel.isPending || j.cancel_requested} onClick={() => cancel.mutate(j.id)}>
                <Square /> {t.common.cancel}
              </Button>
            </div>
            {j.log && <pre className="max-h-48 overflow-auto whitespace-pre-wrap rounded-md bg-muted p-3 font-mono text-xs">{j.log.split('\n').slice(-30).join('\n')}</pre>}
          </CardContent>
        </Card>
      )}
      {j.status === 'failed' && (
        <Alert variant="destructive" title={t.status.failed}>
          {j.error}
        </Alert>
      )}
      {j.status === 'cancelled' && <Alert variant="warning" title={t.status.cancelled} />}
      <ForecastResults key={j.id} job={j} />
    </div>
  )
}

export default function ForecastPage() {
  const { id } = useParams()
  const nav = useNavigate()
  const jobs = useForecastJobs()
  const latestDone = jobs.data?.find((j) => j.status === 'done')
  const current = id ?? undefined
  const currentJob = useForecastJob(current)

  useEffect(() => {
    if (!id && latestDone) nav(`/forecast/${latestDone.id}`, { replace: true })
  }, [id, latestDone, nav])

  return (
    <div className="flex flex-col gap-4">
      <PageHeader title={t.forecast.title} description={t.forecast.intro} />
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[340px_1fr]">
        <div className="flex flex-col gap-4">
          <NewForecastForm onCreated={(j) => nav(`/forecast/${j.id}`)} source={currentJob.data} />
          <Card>
            <CardHeader>
              <CardTitle>{t.forecast.previous}</CardTitle>
            </CardHeader>
            <CardContent className="flex max-h-80 flex-col gap-1 overflow-y-auto">
              {jobs.isLoading ? (
                <RowsSkeleton rows={4} />
              ) : jobs.error ? (
                <ErrorState error={jobs.error} />
              ) : !jobs.data?.length ? (
                <Empty>{t.forecast.noPrevious}</Empty>
              ) : (
                jobs.data.map((j) => (
                  <button
                    key={j.id}
                    type="button"
                    onClick={() => nav(`/forecast/${j.id}`)}
                    className={cn('flex cursor-pointer items-center justify-between gap-2 rounded-md px-2 py-1.5 text-left text-sm hover:bg-accent', j.id === current && 'bg-primary-soft')}
                  >
                    <span className="min-w-0">
                      <span className="block truncate font-medium">{j.model}</span>
                      <span className="text-xs text-muted-foreground">
                        {fmtTs(j.created)} · H{String(j.config.horizon ?? '')}
                        {j.summary?.n_alerts != null && ` · ${fmt(t.forecast.nAlerts, { n: j.summary.n_alerts })}`}
                      </span>
                    </span>
                    <StatusBadge status={j.status} />
                  </button>
                ))
              )}
            </CardContent>
          </Card>
        </div>
        <div className="min-w-0">
          {current ? <JobView id={current} /> : <Empty icon={<Play className="size-6 opacity-60" />}>{t.ux.forecastEmpty}</Empty>}
        </div>
      </div>
    </div>
  )
}
