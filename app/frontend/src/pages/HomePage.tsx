import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { Activity, ArrowRight, Database, FlaskConical, Gauge, Trophy } from 'lucide-react'
import type { EChartsOption } from 'echarts'
import { useDatasets, useExperiments, useHealth, useKpis } from '@/api/hooks'
import type { Dataset, Kpis } from '@/api/types'
import { Chart } from '@/components/Chart'
import { Kpi } from '@/components/Kpi'
import { PageHeader } from '@/components/Layout'
import { Empty, ErrorState, Loading } from '@/components/States'
import { ModelName, StatusBadge } from '@/components/common'
import { ExperimentTable } from '@/components/ExperimentTable'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { buttonVariants } from '@/components/ui/variants'
import { Badge } from '@/components/ui/badge'
import { Alert, Skeleton } from '@/components/ui/misc'
import { AREA_COLORS } from '@/lib/chart'
import { t, fmt } from '@/i18n'
import { fmtDate, fmtInt, fmtNum } from '@/lib/format'

/** MB -> value and unit in GB or TB. */
function traffic(mb: number | null | undefined): { v: string; u: string } {
  if (mb == null || !Number.isFinite(mb)) return { v: '—', u: '' }
  const gb = mb / 1000
  return gb >= 1000 ? { v: (gb / 1000).toFixed(2), u: 'TB' } : { v: gb >= 100 ? gb.toFixed(0) : gb.toFixed(1), u: 'GB' }
}

const nums = (a: unknown): (number | null)[] | undefined => (Array.isArray(a) ? (a as (number | null)[]) : undefined)

function KpiRow({ k }: { k: Kpis }) {
  const l = k.last7
  const w = k.wow
  const s = k.spark
  const tr = traffic(l.traffic_mb)
  const avg = traffic(l.avg_daily_mb_per_cell)
  const ulShare = l.traffic_mb && l.ul_mb != null ? (l.ul_mb / l.traffic_mb) * 100 : null
  const ulPrev = k.prev7.traffic_mb && k.prev7.ul_mb != null ? (k.prev7.ul_mb / k.prev7.traffic_mb) * 100 : null
  const ulDelta = ulShare != null && ulPrev ? ulShare / ulPrev - 1 : null
  return (
    <div className="grid grid-cols-1 gap-3 min-[480px]:grid-cols-2 lg:grid-cols-4">
      <Kpi label={t.kpi.traffic} value={tr.v} unit={tr.u} delta={w.traffic_mb} deltaLabel={t.kpi.vsPrev}
        help={t.kpi.trafficHelp} spark={nums(s.traffic_mb)} />
      <Kpi label={t.kpi.avgCell} value={avg.v} unit={`${avg.u} / day`} delta={w.avg_daily_mb_per_cell} deltaLabel={t.kpi.vsPrev}
        help={t.kpi.avgCellHelp} spark={nums(s.avg_daily_mb_per_cell)} sparkColor="#2463C9" />
      <Kpi label={t.kpi.dlUl} value={ulShare == null ? '—' : ulShare.toFixed(1)} unit="%" delta={ulDelta} deltaGoodWhen="neutral"
        deltaLabel={t.kpi.vsPrev} help={t.kpi.dlUlHelp} spark={nums(s.ul_share_pct)} sparkColor="#8E44AD" />
      <Kpi label={t.kpi.busyHour} value={l.busy_hour == null ? '—' : `${String(l.busy_hour).padStart(2, '0')}:00`}
        sub={l.busy_hour_share_pct != null ? fmt(t.kpi.busyShare, { n: l.busy_hour_share_pct.toFixed(1) }) : undefined}
        help={t.kpi.busyHourHelp} />
      <Kpi label={t.kpi.p95Load} value={l.p95_load_pct == null ? '—' : (l.p95_load_pct * 100).toFixed(1)} unit="%"
        delta={w.p95_load_pct} deltaGoodWhen="down" deltaLabel={t.kpi.vsPrev} help={t.kpi.p95LoadHelp}
        spark={nums(s.p95_load_pct)} sparkColor="#D92D20" />
      <Kpi label={t.kpi.nearCapacity} value={fmtInt(l.cells_near_capacity ?? 0)} sub={fmt(t.kpi.ofCells, { n: l.n_cells ?? 0 })}
        delta={w.cells_near_capacity_abs} deltaKind="abs" deltaGoodWhen="down" deltaLabel={t.kpi.vsPrev}
        help={t.kpi.nearCapacityHelp} />
      <Kpi label={t.kpi.devices} value={fmtNum(l.mean_active_devices, 1)} delta={w.mean_active_devices}
        deltaLabel={t.kpi.vsPrev} help={t.kpi.devicesHelp} spark={nums(s.mean_active_devices)} sparkColor="#1A8F4C"
        sub={l.peak_concurrent_devices != null ? fmt(t.kpi.peakDevices, { n: fmtInt(l.peak_concurrent_devices) }) : undefined} />
      <Kpi label={t.kpi.rsrp} value={fmtNum(l.avg_rsrp_dbm, 1)} unit="dBm" delta={w.avg_rsrp_dbm} deltaGoodWhen="up"
        deltaLabel={t.kpi.vsPrev} help={t.kpi.rsrpHelp} spark={nums(s.avg_rsrp_dbm)} sparkColor="#0E9AA7"
        sub={l.poor_rsrp_pct != null ? fmt(t.kpi.poorRsrp, { n: l.poor_rsrp_pct.toFixed(2) }) : undefined} />
    </div>
  )
}

function LoadByArea({ k }: { k: Kpis }) {
  const rows = useMemo(() => k.last7.load_by_area ?? [], [k.last7.load_by_area])
  const thr = k.thresholds.near_capacity_p95_load
  const option = useMemo<EChartsOption>(() => {
    const mk = (name: string, key: 'p95_load_pct' | 'peak_load_pct', color: string) => ({
      name,
      type: 'bar' as const,
      barMaxWidth: 28,
      itemStyle: { color },
      data: rows.map((r) => (r[key] == null ? null : +(r[key]! * 100).toFixed(1))),
      markLine:
        key === 'peak_load_pct'
          ? {
              silent: true,
              symbol: 'none',
              lineStyle: { type: 'dashed' as const, color: '#D92D20' },
              label: { formatter: `${thr * 100} %` },
              data: [{ yAxis: thr * 100 }],
            }
          : undefined,
    })
    return {
      grid: { left: 44, right: 16, top: 28, bottom: 28 },
      legend: { top: 0, right: 0, data: [t.kpi.p95, t.kpi.peak] },
      tooltip: { trigger: 'axis', valueFormatter: (v) => `${v} %` },
      xAxis: { type: 'category', data: rows.map((r) => `${r.area_type} (${r.n_cells})`), axisLabel: { interval: 0, fontSize: 11 } },
      yAxis: { type: 'value', name: '%', min: 0 },
      series: [mk(t.kpi.p95, 'p95_load_pct', AREA_COLORS.urban ?? '#F16E00'), mk(t.kpi.peak, 'peak_load_pct', '#8E95A3')],
    }
  }, [rows, thr])
  return <Chart option={option} height={220} />
}

function CellList({
  dsId,
  title,
  help,
  items,
}: {
  dsId: string
  title: string
  help: string
  items: { cell_id: string; area_type: string | null; value: string; delta?: number | null }[]
}) {
  return (
    <div className="min-w-0">
      <h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground" title={help}>
        {title}
      </h4>
      <ul className="divide-y divide-border text-sm">
        {items.map((c) => (
          <li key={c.cell_id}>
            <Link
              to={`/data/${encodeURIComponent(dsId)}/cell/${encodeURIComponent(c.cell_id)}`}
              className="flex items-center justify-between gap-2 py-1.5 hover:text-primary"
            >
              <span className="flex min-w-0 items-center gap-2">
                <span className="truncate font-medium">{c.cell_id}</span>
                {c.area_type && <Badge variant="outline">{c.area_type}</Badge>}
              </span>
              <span className="tabular shrink-0 text-xs">
                {c.value}
                {c.delta != null && (
                  <span className={c.delta >= 0 ? 'ml-1.5 text-success' : 'ml-1.5 text-destructive'}>
                    {c.delta >= 0 ? '+' : ''}
                    {(c.delta * 100).toFixed(1)} %
                  </span>
                )}
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </div>
  )
}

function Health({ dsId, k }: { dsId: string; k: Kpis }) {
  const gt = k.ground_truth
  const fmtTr = (mb: number) => {
    const x = traffic(mb)
    return `${x.v} ${x.u}`
  }
  const busiest = k.cells.busiest.map((c) => ({ cell_id: c.cell_id, area_type: c.area_type, delta: c.wow, value: fmtTr(c.traffic_mb) }))
  const growing = k.cells.fastest_growing.map((c) => ({ cell_id: c.cell_id, area_type: c.area_type, delta: c.growth, value: fmtTr(c.traffic_mb) }))
  return (
    <section className="flex flex-col gap-3">
      <h2 className="flex items-center gap-2 text-sm font-semibold uppercase tracking-wide text-muted-foreground">
        <Gauge className="size-4" /> {t.kpi.health}
      </h2>
      <div className="grid grid-cols-1 gap-3 lg:grid-cols-5">
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle title={t.kpi.loadByAreaHelp}>{t.kpi.loadByArea}</CardTitle>
          </CardHeader>
          <CardContent>
            {k.last7.load_by_area?.length ? <LoadByArea k={k} /> : <Empty>—</Empty>}
            {k.last7.availability_pct != null && (
              <p className="mt-2 text-xs text-muted-foreground">
                {t.kpi.availability}: {k.last7.availability_pct.toFixed(2)} %
              </p>
            )}
            {gt && (
              <p className="text-xs text-muted-foreground">
                {fmt(t.kpi.groundTruthLine, {
                  o: gt.outages?.last7 ?? '—',
                  a: gt.anomalies?.last7 ?? '—',
                  e: gt.events?.last7 ?? '—',
                  total: [gt.outages?.total, gt.anomalies?.total, gt.events?.total].map((x) => x ?? '—').join(' / '),
                })}
              </p>
            )}
          </CardContent>
        </Card>
        <Card className="lg:col-span-3">
          <CardContent className="grid grid-cols-1 gap-4 pt-4 sm:grid-cols-2">
            <CellList dsId={dsId} title={t.kpi.busiest} help={t.kpi.busiestHelp} items={busiest} />
            <CellList dsId={dsId} title={t.kpi.growing} help={t.kpi.growingHelp} items={growing} />
          </CardContent>
        </Card>
      </div>
    </section>
  )
}

function Benchmark({ dsId, b }: { dsId: string; b: Kpis['benchmark'] }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Trophy className="size-4 text-primary" /> {t.kpi.benchmark}
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {!b ? (
          <>
            <p className="text-sm text-muted-foreground">{t.kpi.benchmarkNone}</p>
            <div>
              <Link to={`/experiments/new?dataset=${encodeURIComponent(dsId)}`} className={buttonVariants({ size: 'sm' })}>
                {t.kpi.runBenchmark}
              </Link>
            </div>
          </>
        ) : (
          <>
            <div className="flex flex-wrap items-baseline gap-x-6 gap-y-2">
              <div>
                <div className="text-xs text-muted-foreground">{t.home.best}</div>
                <div className="text-lg font-semibold">
                  <ModelName name={b.best_model} />
                </div>
              </div>
              <div>
                <div className="text-xs text-muted-foreground">MASE</div>
                <div className="tabular text-lg font-semibold">{fmtNum(b.mase, 3)}</div>
              </div>
              <div title={t.kpi.skillHelp}>
                <div className="text-xs text-muted-foreground">{t.kpi.skill}</div>
                <div className={`tabular text-lg font-semibold ${(b.skill_vs_baseline ?? 0) > 0 ? 'text-success' : 'text-destructive'}`}>
                  {b.skill_vs_baseline == null ? '—' : `${b.skill_vs_baseline > 0 ? '+' : ''}${(b.skill_vs_baseline * 100).toFixed(1)} %`}
                </div>
              </div>
            </div>
            <p className="text-xs text-muted-foreground">
              {fmt(t.kpi.models, { n: b.n_models })}
              {b.horizon ? ` · ${fmt(t.kpi.horizon, { n: b.horizon })}` : ''} · {b.baseline} MASE {fmtNum(b.baseline_mase, 3)}
              {b.finished ? ` · ${fmtDate(b.finished)}` : ''}
            </p>
            <div>
              <Link to={`/experiments/${b.experiment_id}`} className={buttonVariants({ variant: 'outline', size: 'sm' })}>
                {t.kpi.openResults} <ArrowRight />
              </Link>
            </div>
          </>
        )}
      </CardContent>
    </Card>
  )
}

function DatasetStrip({ list, selected, onSelect }: { list: Dataset[]; selected?: string; onSelect: (id: string) => void }) {
  return (
    <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 xl:grid-cols-3">
      {list.map((d) => (
        <Card key={d.id} className={`flex items-center justify-between gap-2 p-3 ${d.id === selected ? 'border-primary/60' : ''}`}>
          <button type="button" className="min-w-0 flex-1 text-left" onClick={() => d.status === 'ready' && onSelect(d.id)}>
            <div className="truncate text-sm font-semibold">{d.name}</div>
            <div className="tabular text-xs text-muted-foreground">
              {fmtInt(d.n_series)} {t.home.series} · {fmtInt(d.n_rows)} {t.home.rows} · {fmtDate(d.start)} → {fmtDate(d.end)}
            </div>
          </button>
          <StatusBadge status={d.status} />
          <Link to={`/data/${d.id}`} className={buttonVariants({ variant: 'ghost', size: 'sm' })} aria-label={t.nav.data}>
            <Database />
          </Link>
        </Card>
      ))}
    </div>
  )
}

export default function HomePage() {
  const ds = useDatasets()
  const ex = useExperiments({ poll: true })
  const health = useHealth()
  const builtin = health.data?.builtin_dataset as { available?: boolean; message?: string } | undefined
  const [picked, setPicked] = useState<string>()
  const ready = ds.data?.filter((d) => d.status === 'ready') ?? []
  const dsId = picked && ready.some((d) => d.id === picked) ? picked : (ready.find((d) => d.id === 'builtin') ?? ready[0])?.id
  const kpis = useKpis(dsId)
  const cur = ready.find((d) => d.id === dsId)

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title={t.home.title}
        description={t.home.intro}
        actions={
          <>
            <Link to="/experiments/new" className={buttonVariants()}>
              <FlaskConical /> {t.home.newExperiment}
            </Link>
            <Link to="/forecast" className={buttonVariants({ variant: 'outline' })}>
              <Activity /> {t.home.forecast}
            </Link>
          </>
        }
      />

      {builtin && builtin.available === false && (
        <Alert variant="warning" title={t.home.datasetMissing}>
          {builtin.message}
        </Alert>
      )}

      {ds.isLoading ? (
        <Loading />
      ) : ds.error ? (
        <ErrorState error={ds.error} onRetry={() => ds.refetch()} />
      ) : !ds.data?.length ? (
        <Empty>{t.home.datasetMissing}</Empty>
      ) : (
        <>
          <section className="flex flex-col gap-3">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h2 className="flex items-center gap-2 text-sm font-semibold uppercase tracking-wide text-muted-foreground">
                <Gauge className="size-4" /> {t.kpi.heroTitle}
                {cur && <span className="font-normal normal-case tracking-normal">· {cur.name}</span>}
              </h2>
              {kpis.data && <span className="text-xs text-muted-foreground">{fmt(t.kpi.window, { date: fmtDate(kpis.data.period.end) })}</span>}
            </div>
            {kpis.isLoading ? (
              <div className="grid grid-cols-1 gap-3 min-[480px]:grid-cols-2 lg:grid-cols-4">
                {Array.from({ length: 8 }, (_, i) => (
                  <Skeleton key={i} className="h-32" />
                ))}
              </div>
            ) : kpis.error || !kpis.data ? (
              <ErrorState error={kpis.error ?? new Error(t.kpi.loadError)} onRetry={() => kpis.refetch()} />
            ) : (
              <KpiRow k={kpis.data} />
            )}
          </section>

          {kpis.data && dsId && (
            <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
              <div className="xl:col-span-2">
                <Health dsId={dsId} k={kpis.data} />
              </div>
              <div className="flex flex-col gap-3">
                <h2 className="flex items-center gap-2 text-sm font-semibold uppercase tracking-wide text-muted-foreground">
                  <Trophy className="size-4" /> {t.kpi.benchmark}
                </h2>
                <Benchmark dsId={dsId} b={kpis.data.benchmark} />
              </div>
            </div>
          )}

          <section className="flex flex-col gap-3">
            <h2 className="flex items-center gap-2 text-sm font-semibold uppercase tracking-wide text-muted-foreground">
              <Database className="size-4" /> {t.home.datasets}
            </h2>
            <DatasetStrip list={ds.data} selected={dsId} onSelect={setPicked} />
          </section>
        </>
      )}

      <section className="flex flex-col gap-3">
        <div className="flex items-center justify-between">
          <h2 className="flex items-center gap-2 text-sm font-semibold uppercase tracking-wide text-muted-foreground">
            <FlaskConical className="size-4" /> {t.home.latestExperiments}
          </h2>
          <Link to="/experiments" className={buttonVariants({ variant: 'link', size: 'sm' })}>
            {t.home.viewAll} <ArrowRight />
          </Link>
        </div>
        <Card>
          {ex.isLoading ? (
            <Loading className="px-4" />
          ) : ex.error ? (
            <ErrorState error={ex.error} onRetry={() => ex.refetch()} className="m-4" />
          ) : !ex.data?.length ? (
            <Empty className="m-4">{t.home.noExperiments}</Empty>
          ) : (
            <ExperimentTable rows={ex.data.slice(0, 5)} />
          )}
        </Card>
      </section>
    </div>
  )
}
