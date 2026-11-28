import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useQueries } from '@tanstack/react-query'
import type { EChartsOption } from 'echarts'
import { api } from '@/api/client'
import { useExperiments } from '@/api/hooks'
import type { Leaderboard } from '@/api/types'
import { PageHeader } from '@/components/Layout'
import { Chart } from '@/components/Chart'
import { Empty, ErrorState, Loading } from '@/components/States'
import { StatusBadge } from '@/components/common'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Field } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { CompareSummary, DeltaTable } from '@/features/results/CompareDelta'
import { deltaChartOption, type CompareItem } from '@/features/results/compare'
import { LeaderboardTable } from '@/features/results/LeaderboardTable'
import { fmt, label, t } from '@/i18n'
import { colorFor } from '@/lib/chart'
import { fmtTs } from '@/lib/format'
import { fmtMetric, METRICS } from '@/lib/metrics'
import { cn } from '@/lib/utils'

export default function ComparePage() {
  const ex = useExperiments()
  const [params, setParams] = useSearchParams()
  const sel = (params.get('ids') ?? '').split(',').filter(Boolean)
  const setSel = (next: string[] | ((prev: string[]) => string[])) => {
    const v = typeof next === 'function' ? next(sel) : next
    setParams((p) => {
      const n = new URLSearchParams(p)
      if (v.length) n.set('ids', v.join(','))
      else n.delete('ids')
      return n
    }, { replace: true })
  }
  const [metric, setMetric] = useState('mase')
  const [refId, setRefId] = useState<string | null>(null)
  const done = (ex.data ?? []).filter((e) => e.status === 'done' || e.status === 'cancelled' || e.status === 'failed')
  const chosen = done.filter((e) => sel.includes(e.id))

  const lbs = useQueries({
    queries: chosen.map((e) => ({
      queryKey: ['leaderboard', e.id, metric, 'all'],
      queryFn: () => api.get<Leaderboard>(`/experiments/${encodeURIComponent(e.id)}/leaderboard`, { metric }),
      retry: 0,
    })),
  })

  const items: CompareItem[] = lbs.flatMap((q, i) => (q.data ? [{ e: chosen[i], lb: q.data }] : []))
  const refIdx = Math.max(0, items.findIndex((x) => x.e.id === refId))
  const allLoaded = lbs.every((q) => !q.isLoading) && items.length >= 2
  const deltaOpt = allLoaded ? deltaChartOption(items, metric, refIdx) : null

  const chart = ((): EChartsOption | null => {
    const ok = lbs.map((q, i) => ({ q, e: chosen[i] })).filter((x) => x.q.data)
    if (ok.length < 2) return null
    const models = Array.from(new Set(ok.flatMap((x) => x.q.data!.rows.filter((r) => r.status === 'done').map((r) => r.model))))
    return {
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, valueFormatter: (v) => fmtMetric(metric, v) },
      legend: { top: 0, type: 'scroll' },
      grid: { left: 56, right: 16, top: 40, bottom: 90 },
      xAxis: { type: 'category', data: models, axisLabel: { rotate: 35, interval: 0 } },
      yAxis: { type: 'value', name: t.metrics[metric] ?? metric },
      series: ok.map((x, i) => ({
        name: x.e.name,
        type: 'bar',
        itemStyle: { color: colorFor(i) },
        data: models.map((m) => {
          const r = x.q.data!.rows.find((rr) => rr.model === m) as unknown as Record<string, number> | undefined
          return r?.[metric] ?? null
        }),
      })),
    }
  })()

  const settingRows: [string, (e: (typeof chosen)[number]) => string][] = [
    [t.common.dataset, (e) => e.dataset_id],
    [t.common.frequency, (e) => label(t.freq, e.config.freq ?? 'h')],
    [t.common.horizon, (e) => String(e.config.horizon)],
    [t.wizard.evalWindow, (e) => `${e.config.eval_start} → ${e.config.eval_end}`],
    [t.wizard.steps.cells, (e) => String(e.summary?.n_cells ?? e.config.n_cells ?? e.config.cells?.length ?? t.common.all)],
    [t.wizard.paramPreset, (e) => String(e.config.preset)],
    [t.wizard.steps.covariates, (e) => (e.config.covariates?.use ? (e.config.covariates.study ? t.results.covStudyBadge : t.results.covBadge) : t.common.no)],
    [t.wizard.steps.missing, (e) => String(e.config.missing)],
  ]

  return (
    <div className="flex flex-col gap-4">
      <PageHeader title={t.compare.title} description={t.compare.intro} />
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-end justify-between gap-2">
            <CardTitle>{t.compare.pick}</CardTitle>
            <Field label={t.common.metric} className="w-44">
              <Select value={metric} onValueChange={setMetric} options={METRICS.map((m) => ({ value: m, label: t.metrics[m] }))} />
            </Field>
          </div>
        </CardHeader>
        <CardContent>
          {ex.isLoading ? (
            <Loading />
          ) : ex.error ? (
            <ErrorState error={ex.error} onRetry={() => ex.refetch()} />
          ) : !done.length ? (
            <Empty>{t.home.noExperiments}</Empty>
          ) : (
            <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">
              {done.map((e) => (
                <div key={e.id} className={cn('rounded-md border p-2', sel.includes(e.id) ? 'border-primary bg-primary-soft' : 'border-border')}>
                  <Checkbox
                    checked={sel.includes(e.id)}
                    onCheckedChange={(on) => setSel((s) => (on ? [...s, e.id] : s.filter((x) => x !== e.id)))}
                    label={
                      <span className="flex flex-wrap items-center gap-1.5">
                        <span className="font-medium">{e.name}</span>
                        <StatusBadge status={e.status} />
                      </span>
                    }
                    description={`${e.id} · ${fmtTs(e.created)} · ${label(t.freq, e.config.freq ?? 'h')} H${e.config.horizon} · ${e.config.eval_start} → ${e.config.eval_end}`}
                  />
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      {chosen.length < 2 ? (
        <Empty>{t.compare.needTwo}</Empty>
      ) : (
        <>
          {!allLoaded ? (
            lbs.some((q) => q.isLoading) ? <Loading /> : <Empty>{t.compare.needTwo}</Empty>
          ) : (
            <>
              <CompareSummary items={items} />
              <Card>
                <CardHeader>
                  <div className="flex flex-wrap items-end justify-between gap-2">
                    <div>
                      <CardTitle>{fmt(t.resultsX.compare.deltaTitle, { metric: t.metrics[metric] ?? metric })}</CardTitle>
                      <CardDescription>
                        {t.resultsX.compare.deltaHint} {t.resultsX.compare.onlyIn}
                      </CardDescription>
                    </div>
                    <Field label={t.resultsX.compare.reference} className="w-64">
                      <Select value={items[refIdx].e.id} onValueChange={setRefId} options={items.map((x) => ({ value: x.e.id, label: x.e.name }))} />
                    </Field>
                  </div>
                </CardHeader>
                <CardContent className="p-0">
                  <DeltaTable items={items} metric={metric} refIdx={refIdx} />
                </CardContent>
              </Card>
              <div className="grid gap-4 xl:grid-cols-2">
                <Card>
                  <CardHeader>
                    <CardTitle>{fmt(t.resultsX.compare.deltaChart, { metric: t.metrics[metric] ?? metric })}</CardTitle>
                    <CardDescription>{items[refIdx].e.name}</CardDescription>
                  </CardHeader>
                  <CardContent>{deltaOpt && <Chart option={deltaOpt} height={Math.max(260, ((deltaOpt.yAxis as { data: string[] }).data.length * (items.length - 1) * 14) + 90)} />}</CardContent>
                </Card>
                <Card>
                  <CardHeader>
                    <CardTitle>{fmt(t.compare.chart, { metric: t.metrics[metric] ?? metric })}</CardTitle>
                  </CardHeader>
                  <CardContent>{chart ? <Chart option={chart} height={360} /> : <Loading />}</CardContent>
                </Card>
              </div>
            </>
          )}
          <Card>
            <CardHeader>
              <CardTitle>{t.compare.configDiff}</CardTitle>
            </CardHeader>
            <CardContent className="p-0">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead />
                    {chosen.map((e) => (
                      <TableHead key={e.id} className="normal-case">
                        <Link className="hover:text-primary" to={`/experiments/${e.id}`}>
                          {e.name}
                        </Link>
                      </TableHead>
                    ))}
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {settingRows.map(([k, f]) => {
                    const vals = chosen.map(f)
                    const differs = new Set(vals).size > 1
                    return (
                      <TableRow key={k}>
                        <TableCell className="text-muted-foreground">{k}</TableCell>
                        {vals.map((v, i) => (
                          <TableCell key={chosen[i].id} className={cn(differs && 'font-medium text-primary')}>
                            {v}
                          </TableCell>
                        ))}
                      </TableRow>
                    )
                  })}
                </TableBody>
              </Table>
            </CardContent>
          </Card>
          <h2 className="text-sm font-semibold uppercase tracking-wide text-muted-foreground">{t.compare.sideBySide}</h2>
          <div className={cn('grid gap-4', chosen.length === 2 ? '2xl:grid-cols-2' : '2xl:grid-cols-3')}>
            {chosen.map((e, i) => (
              <Card key={e.id}>
                <CardHeader>
                  <CardTitle>
                    <Link to={`/experiments/${e.id}`} className="hover:text-primary">
                      {e.name}
                    </Link>
                  </CardTitle>
                  <CardDescription>{e.id}</CardDescription>
                </CardHeader>
                <CardContent className="p-0">
                  {lbs[i]?.error ? (
                    <ErrorState error={lbs[i].error} className="m-4" />
                  ) : lbs[i]?.data ? (
                    <LeaderboardTable rows={lbs[i].data!.rows} metric={metric} compact />
                  ) : (
                    <Loading className="px-4" />
                  )}
                </CardContent>
              </Card>
            ))}
          </div>
        </>
      )}
    </div>
  )
}
