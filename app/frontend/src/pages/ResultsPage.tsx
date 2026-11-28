import { useMemo, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { Activity, Download, FileText, Play } from 'lucide-react'
import { apiUrl, isApiError } from '@/api/client'
import { useDiagnostics, useExperiment, useExperimentForecasts, useLeaderboard, useMetrics, useModels, useOrigins } from '@/api/hooks'
import type { CovariateGainRow, MetricRow } from '@/api/types'
import { PageHeader } from '@/components/Layout'
import { Chart } from '@/components/Chart'
import { ForecastChart } from '@/components/ForecastChart'
import { ChartSkeleton, Empty, ErrorState, Loading } from '@/components/States'
import { StatusBadge } from '@/components/common'
import { Badge } from '@/components/ui/badge'
import { buttonVariants } from '@/components/ui/variants'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Field } from '@/components/ui/input'
import { Alert } from '@/components/ui/misc'
import { Select } from '@/components/ui/select'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { LeaderboardTable } from '@/features/results/LeaderboardTable'
import { maseBarOption } from '@/features/results/charts'
import { BiasPanel, CostPanel, ErrorsPanel, RobustnessPanel, UncertaintyPanel } from '@/features/results/DiagnosticPanels'
import { ExplainPanel } from '@/features/results/ExplainPanel'
import { KeyFindings, KpiStrip } from '@/features/results/KpiStrip'
import { presetModels, type ModelPreset } from '@/features/results/insights'
import { ModelFilter } from '@/features/results/ModelFilter'
import { modelColor } from '@/features/results/palette'
import { fmt, label, t } from '@/i18n'
import { fmtSeconds, fmtTs, stepsToHuman } from '@/lib/format'
import { fmtMetric, lowerIsBetter, METRICS } from '@/lib/metrics'
import { segmentOptions } from '@/lib/segments'
import { cn } from '@/lib/utils'

const metricOptions = METRICS.map((m) => ({ value: m, label: t.metrics[m] ?? m }))

function SegmentTable({ rows, models, metric }: { rows: MetricRow[]; models: string[]; metric: string }) {
  const groups = useMemo(() => {
    const g = new Map<string, Map<string, MetricRow>>()
    for (const r of rows) {
      const k = `${r.dimension}\u0000${r.value}`
      const m = g.get(k) ?? new Map()
      m.set(r.model, r)
      g.set(k, m)
    }
    return [...g.entries()]
  }, [rows])
  const cols = models.filter((m) => rows.some((r) => r.model === m))
  const lib = lowerIsBetter(metric)
  if (!rows.length) return <Empty>{t.results.noRows}</Empty>
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>{t.results.dimension}</TableHead>
          <TableHead>{t.common.value}</TableHead>
          {cols.map((m) => (
            <TableHead key={m} className="text-right normal-case">
              {m}
            </TableHead>
          ))}
        </TableRow>
      </TableHeader>
      <TableBody>
        {groups.map(([k, byModel]) => {
          const [dim, val] = k.split('\u0000')
          const vals = cols.map((m) => byModel.get(m)?.[metric]).filter((v): v is number => typeof v === 'number')
          const best = lib === null ? vals.reduce((a, b) => (Math.abs(b - 0.8) < Math.abs(a - 0.8) ? b : a), vals[0]) : lib ? Math.min(...vals) : Math.max(...vals)
          return (
            <TableRow key={k}>
              <TableCell className="text-muted-foreground">{label(t.segmentDim, dim)}</TableCell>
              <TableCell className="font-medium">{label({ ...t.area, ...t.periodName, ...t.specialDay }, val)}</TableCell>
              {cols.map((m) => {
                const v = byModel.get(m)?.[metric]
                return (
                  <TableCell key={m} className={cn('tabular text-right', v === best && 'font-semibold text-primary')}>
                    {fmtMetric(metric, v)}
                  </TableCell>
                )
              })}
            </TableRow>
          )
        })}
      </TableBody>
    </Table>
  )
}

function ForecastPanel({ id, cells, origins, models, defaultModels, target }: { id: string; cells: string[]; origins: string[]; models: string[]; defaultModels: string[]; target: string }) {
  const [cell, setCell] = useState(cells[0])
  const [origin, setOrigin] = useState(origins[origins.length - 1])
  const [chosen, setChosen] = useState<string[]>(defaultModels)
  const [hist, setHist] = useState(7)
  const q = useExperimentForecasts(id, cell, chosen, origin, hist)
  const bands = useMemo(
    () =>
      q.data
        ? chosen
            .filter((m) => q.data!.models[m])
            .map((m) => ({ name: m, ...q.data!.models[m], color: modelColor(m) }))
        : [],
    [q.data, chosen],
  )
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t.results.forecastChart}</CardTitle>
        <div className="flex flex-wrap items-end gap-2 pt-1">
          <Field label={t.common.cell} className="w-48">
            <Select value={cell} onValueChange={setCell} options={cells.map((c) => ({ value: c, label: c }))} />
          </Field>
          <Field label={t.results.origin} className="w-52">
            <Select value={origin} onValueChange={setOrigin} options={origins.map((o) => ({ value: o, label: fmtTs(o) }))} />
          </Field>
          <Field label={t.results.history} className="w-28">
            <Select value={String(hist)} onValueChange={(v) => setHist(Number(v))} options={[1, 3, 7, 14, 28].map((d) => ({ value: String(d), label: `${d} d` }))} />
          </Field>
        </div>
        <div className="flex flex-wrap gap-x-4 gap-y-1.5 pt-2">
          {models.map((m) => (
            <Checkbox
              key={m}
              checked={chosen.includes(m)}
              onCheckedChange={(on) => setChosen((c) => (on ? [...c, m] : c.filter((x) => x !== m)))}
              label={
                <span className="inline-flex items-center gap-1.5 text-xs">
                  <span className="size-2.5 rounded-full" style={{ background: modelColor(m) }} />
                  {m}
                </span>
              }
            />
          ))}
        </div>
      </CardHeader>
      <CardContent>
        {!chosen.length ? (
          <Empty>{t.results.chooseModels}</Empty>
        ) : q.error ? (
          <ErrorState error={q.error} />
        ) : !q.data ? (
          <ChartSkeleton height={380} />
        ) : (
          <ForecastChart actual={q.data.actual} models={bands} origin={q.data.origin} yName={target} height={380} />
        )}
      </CardContent>
    </Card>
  )
}

const TABS = ['overview', 'errors', 'uncertainty', 'robustness', 'bias', 'cost', 'explain', 'segments', 'forecasts'] as const
type Tab = (typeof TABS)[number]
const DIAG_TABS: Tab[] = ['errors', 'uncertainty', 'robustness', 'bias', 'cost']

export default function ResultsPage() {
  const { id } = useParams()
  const [params, setParams] = useSearchParams()
  const exp = useExperiment(id, true)
  const models = useModels()
  const [metric, setMetric] = useState('mase')
  const [segment, setSegment] = useState('all')
  const [segMetric, setSegMetric] = useState('mase')
  const [preset, setPreset] = useState<ModelPreset | null>(null)
  const [custom, setCustom] = useState<string[]>([])
  const [withEns, setWithEns] = useState(true)
  const tab: Tab = (TABS as readonly string[]).includes(params.get('tab') ?? '') ? (params.get('tab') as Tab) : 'overview'
  const setTab = (v: string) =>
    setParams(
      (p) => {
        const n = new URLSearchParams(p)
        if (v === 'overview') n.delete('tab')
        else n.set('tab', v)
        return n
      },
      { replace: true },
    )

  const e = exp.data
  const hasResults = !!e && e.status !== 'queued'
  const lb = useLeaderboard(id, metric, segment, hasResults, withEns)
  const lbAll = useLeaderboard(id, 'mase', 'all', hasResults, withEns)
  const ready = !!lbAll.data
  const bySeg = useMetrics(id, 'segment', ready && tab === 'segments')
  const origins = useOrigins(id, ready)
  const diagAll = useDiagnostics(id, 'all', ready, withEns)
  const isDiagTab = DIAG_TABS.includes(tab)
  const diagSeg = useDiagnostics(id, segment, ready && segment !== 'all' && isDiagTab, withEns)
  const diag = segment === 'all' ? diagAll : diagSeg

  const labels = useMemo(() => Object.fromEntries((models.data ?? []).map((m) => [m.name, m.label])), [models.data])
  const order = useMemo(() => (lbAll.data?.rows ?? []).filter((r) => r.status === 'done').map((r) => r.model), [lbAll.data])
  const families = useMemo(() => Object.fromEntries((lbAll.data?.rows ?? []).map((r) => [r.model, r.family])), [lbAll.data])
  // best single model (post-hoc ensembles cannot be used in forecast mode)
  const best = order.find((m) => families[m] !== 'ensemble')
  const baseline = lbAll.data?.baseline ?? e?.config.baseline ?? 'seasonal_naive'
  const diagOrder = useMemo(() => (diag.data ? diag.data.models.map((m) => m.model) : order), [diag.data, order])
  const effPreset: ModelPreset = preset ?? (diagOrder.length > 8 ? 'top' : 'all')
  const visible = useMemo(
    () => (effPreset === 'custom' ? diagOrder.filter((m) => custom.includes(m)) : presetModels(effPreset, diagOrder, families, baseline)),
    [effPreset, custom, diagOrder, families, baseline],
  )

  const barOpt = useMemo(() => (lb.data ? maseBarOption(lb.data.rows, metric) : null), [lb.data, metric])

  if (exp.isLoading) return <Loading />
  if (exp.error || !e) return <ErrorState error={exp.error} onRetry={() => exp.refetch()} />
  const c = e.config
  const notReady = lbAll.error && isApiError(lbAll.error) && lbAll.error.status === 404
  const segOptions = lbAll.data ? segmentOptions(lbAll.data.segments_available) : []

  const segmentPicker = (
    <Field label={t.results.segment} className="w-60">
      <Select value={segment} onValueChange={setSegment} options={segOptions} />
    </Field>
  )

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title={e.name}
        description={
          <span className="flex flex-wrap items-center gap-2">
            <StatusBadge status={e.status} title={e.error} /> {e.id} · {e.dataset_id} · {fmtTs(e.created)} · {fmtSeconds(e.runtime_sec)}
          </span>
        }
        actions={
          <>
            {(e.status === 'running' || e.status === 'queued') && (
              <Link to={`/experiments/${e.id}/run`} className={buttonVariants({ variant: 'outline' })}>
                <Play /> {t.run.title}
              </Link>
            )}
            <a href={apiUrl(`/experiments/${e.id}/export`, { format: 'csv' })} className={buttonVariants({ variant: 'outline', size: 'sm' })} download>
              <Download /> {t.results.exportCsv}
            </a>
            <a href={apiUrl(`/experiments/${e.id}/export`, { format: 'csv', part: 'forecasts' })} className={buttonVariants({ variant: 'outline', size: 'sm' })} download>
              <Download /> {t.results.exportForecasts}
            </a>
            <a href={apiUrl(`/experiments/${e.id}/export`, { format: 'html' })} className={buttonVariants({ variant: 'outline', size: 'sm' })} download>
              <FileText /> {t.results.exportHtml}
            </a>
            {best && (
              <Link to={`/forecast?experiment=${e.id}&model=${encodeURIComponent(best)}`} className={buttonVariants({ size: 'sm' })}>
                <Activity /> {t.home.forecast}
              </Link>
            )}
          </>
        }
      />

      <div className="flex flex-wrap gap-1.5">
        <Badge variant="outline">{label(t.freq, c.freq ?? 'h')}</Badge>
        <Badge variant="outline">H = {c.horizon} ({stepsToHuman(c.horizon ?? 24, c.freq ?? 'h')})</Badge>
        <Badge variant="outline">
          {t.wizard.evalWindow}: {c.eval_start} → {c.eval_end}
        </Badge>
        <Badge variant="outline">{fmt(t.results.stepRefit, { s: stepsToHuman(c.step ?? 24, c.freq ?? 'h'), r: stepsToHuman(c.refit_every ?? 168, c.freq ?? 'h') })}</Badge>
        {e.summary?.n_cells != null && <Badge variant="outline">{e.summary.n_cells} {t.common.cells}</Badge>}
        {e.summary?.n_origins != null && <Badge variant="outline">{fmt(t.results.nOrigins, { n: e.summary.n_origins })}</Badge>}
        <Badge variant="outline">{fmt(t.results.presetBadge, { p: String(c.preset) })}</Badge>
        <Badge variant="outline">{fmt(t.results.missingBadge, { m: String(c.missing) })}</Badge>
        {c.covariates?.use && <Badge variant="info">{c.covariates.study ? t.results.covStudyBadge : t.results.covBadge}</Badge>}
        {c.final_evaluation && <Badge variant="warning">{t.results.finalBadge}</Badge>}
      </div>

      {notReady ? (
        <Alert variant="info" title={fmt(t.results.notReady, { status: e.status })}>
          {e.error}
        </Alert>
      ) : lbAll.error ? (
        <ErrorState error={lbAll.error} onRetry={() => lbAll.refetch()} />
      ) : !lbAll.data ? (
        <Loading />
      ) : (
        <>
          <KpiStrip rows={lbAll.data.rows} baseline={baseline} runtimeSec={e.runtime_sec} />
          <KeyFindings rows={lbAll.data.rows} gain={lbAll.data.covariate_gain} baseline={baseline} diag={diagAll.data} labels={labels} />

          <Tabs value={tab} onValueChange={setTab}>
            <div className="flex flex-wrap items-end justify-between gap-2">
              <TabsList>
                {TABS.map((k) => (
                  <TabsTrigger key={k} value={k}>
                    {t.resultsX.tabs[k]}
                  </TabsTrigger>
                ))}
              </TabsList>
              <div className="flex flex-wrap items-end gap-3">
                <span title={t.resultsX.ensToggleHint} className="pb-2">
                  <Checkbox checked={withEns} onCheckedChange={(on) => setWithEns(!!on)} label={<span className="text-sm">{t.resultsX.ensToggle}</span>} />
                </span>
                {isDiagTab && segmentPicker}
              </div>
            </div>

            {isDiagTab && (
              <ModelFilter
                order={diagOrder}
                selected={visible}
                preset={effPreset}
                onChange={(p, ms) => {
                  setPreset(p)
                  if (p === 'custom') setCustom(ms)
                }}
              />
            )}

            <TabsContent value="overview" className="flex flex-col gap-4">
              <Card>
                <CardHeader>
                  <div className="flex flex-wrap items-end justify-between gap-2">
                    <div>
                      <CardTitle>{t.results.leaderboard}</CardTitle>
                      <CardDescription>{t.metricHelp[metric]}</CardDescription>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      <Field label={t.results.sortBy} className="w-44">
                        <Select value={metric} onValueChange={setMetric} options={metricOptions} />
                      </Field>
                      {segmentPicker}
                    </div>
                  </div>
                </CardHeader>
                <CardContent className="p-0">
                  {lb.error ? <ErrorState error={lb.error} className="m-4" /> : lb.data ? <LeaderboardTable rows={lb.data.rows} metric={metric} labels={labels} /> : <Loading className="px-4" />}
                </CardContent>
              </Card>
              <div className="grid gap-4 xl:grid-cols-2">
                <Card>
                  <CardHeader>
                    <CardTitle>
                      {t.metrics[metric] ?? metric} — {segment === 'all' ? t.segmentDim.all : segment}
                    </CardTitle>
                    {metric === 'mase' && <CardDescription>{t.results.lineBaseline}</CardDescription>}
                  </CardHeader>
                  <CardContent>{barOpt ? <Chart option={barOpt} height={Math.max(240, order.length * 30 + 50)} loading={lb.isFetching} /> : <ChartSkeleton />}</CardContent>
                </Card>
                <CovGainCard rows={lbAll.data.covariate_gain} labels={labels} />
              </div>
            </TabsContent>

            {isDiagTab &&
              (diag.error ? (
                <ErrorState error={diag.error} title={t.resultsX.diagError} onRetry={() => diag.refetch()} />
              ) : !diag.data ? (
                <div className="grid gap-4 xl:grid-cols-2">
                  <ChartSkeleton height={340} />
                  <ChartSkeleton height={340} />
                </div>
              ) : !visible.length ? (
                <Empty>{t.results.chooseModels}</Empty>
              ) : (
                <>
                  <TabsContent value="errors">
                    <ErrorsPanel diag={diag.data} models={visible} baseline={baseline} />
                  </TabsContent>
                  <TabsContent value="uncertainty">
                    <UncertaintyPanel diag={diag.data} models={visible} baseline={baseline} />
                  </TabsContent>
                  <TabsContent value="robustness">
                    <RobustnessPanel diag={diag.data} models={visible} baseline={baseline} />
                  </TabsContent>
                  <TabsContent value="bias">
                    <BiasPanel diag={diag.data} models={visible} baseline={baseline} />
                  </TabsContent>
                  <TabsContent value="cost">
                    <CostPanel diag={diag.data} models={visible} baseline={baseline} rows={lbAll.data.rows} />
                  </TabsContent>
                </>
              ))}

            <TabsContent value="explain">{tab === 'explain' && <ExplainPanel id={e.id} order={order} />}</TabsContent>

            <TabsContent value="segments">
              <Card>
                <CardHeader>
                  <div className="flex items-center justify-between gap-2">
                    <CardTitle>{t.results.segmentTable}</CardTitle>
                    <Select className="w-44" value={segMetric} onValueChange={setSegMetric} options={metricOptions.filter((m) => !['mase_median', 'mean_rank'].includes(m.value))} />
                  </div>
                </CardHeader>
                <CardContent className="p-0">
                  {bySeg.error ? <ErrorState error={bySeg.error} className="m-4" /> : bySeg.data ? <SegmentTable rows={bySeg.data.rows} models={order} metric={segMetric} /> : <Loading className="px-4" />}
                </CardContent>
              </Card>
            </TabsContent>

            <TabsContent value="forecasts">
              {origins.error ? (
                <ErrorState error={origins.error} />
              ) : origins.data && origins.data.cells.length && origins.data.origins.length ? (
                <ForecastPanel
                  id={e.id}
                  cells={origins.data.cells}
                  origins={origins.data.origins}
                  models={origins.data.models}
                  defaultModels={[best, baseline].filter((m, i, a): m is string => !!m && origins.data!.models.includes(m) && a.indexOf(m) === i)}
                  target={c.target ?? 'traffic_mb'}
                />
              ) : (
                <Loading />
              )}
            </TabsContent>
          </Tabs>
        </>
      )}
    </div>
  )
}

function CovGainCard({ rows, labels }: { rows: CovariateGainRow[]; labels: Record<string, string> }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t.results.covGain}</CardTitle>
        <CardDescription>{t.wizard.studyHint}</CardDescription>
      </CardHeader>
      <CardContent className="p-0">
        {!rows.length ? (
          <Empty className="m-4">{t.results.covGainEmpty}</Empty>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>{t.common.model}</TableHead>
                <TableHead className="text-right">{t.results.univariate}</TableHead>
                <TableHead className="text-right">{t.results.withCov}</TableHead>
                <TableHead className="text-right">{t.results.gain}</TableHead>
                <TableHead className="text-right">{t.results.gainPct}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {rows.map((g) => (
                <TableRow key={g.model}>
                  <TableCell className="font-medium">{labels[g.model] ?? g.model}</TableCell>
                  <TableCell className="tabular text-right">{fmtMetric('mase', g.mase_univariate)}</TableCell>
                  <TableCell className="tabular text-right">{fmtMetric('mase', g.mase_covariates)}</TableCell>
                  <TableCell className={cn('tabular text-right font-medium', (g.gain ?? 0) > 0 ? 'text-success' : (g.gain ?? 0) < 0 ? 'text-destructive' : '')}>
                    {g.gain != null ? (g.gain > 0 ? '+' : '') + g.gain.toFixed(3) : '—'}
                  </TableCell>
                  <TableCell className="tabular text-right">{fmtMetric('gain_pct', g.gain_pct)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </CardContent>
    </Card>
  )
}