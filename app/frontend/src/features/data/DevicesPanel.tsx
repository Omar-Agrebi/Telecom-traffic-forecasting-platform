import { useMemo, useState } from 'react'
import type { EChartsOption } from 'echarts'
import { useDevicesSummary } from '@/api/hooks'
import type { Dataset, UsageDist } from '@/api/types'
import { Chart } from '@/components/Chart'
import { ChartSkeleton, Empty, ErrorState, Loading } from '@/components/States'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Select } from '@/components/ui/select'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { t } from '@/i18n'
import { colorFor } from '@/lib/chart'
import { fmtInt, fmtNum } from '@/lib/format'
import { isApiError } from '@/api/client'

function boxOption(dists: Record<string, UsageDist>): EChartsOption {
  const keys = Object.keys(dists).sort((a, b) => dists[b].mean_mb - dists[a].mean_mb)
  return {
    tooltip: {
      trigger: 'item',
      formatter: (p: unknown) => {
        const name = (p as { name: string }).name
        const d = dists[name]
        if (!d) return name
        const q = d.percentiles_mb
        return `<b>${name}</b><br/>mean ${fmtNum(d.mean_mb)} MB<br/>p10 ${fmtNum(q.p10)} · p25 ${fmtNum(q.p25)} · p50 ${fmtNum(q.p50)}<br/>p75 ${fmtNum(q.p75)} · p90 ${fmtNum(q.p90)} · p99 ${fmtNum(q.p99)}`
      },
    },
    grid: { left: 90, right: 24, top: 16, bottom: 40 },
    yAxis: { type: 'category', data: keys, inverse: true },
    xAxis: { type: 'log', name: t.data.mbPerDeviceDay, nameLocation: 'middle', nameGap: 26, min: 0.01 },
    series: [
      {
        type: 'boxplot',
        data: keys.map((k) => {
          const q = dists[k].percentiles_mb
          return [Math.max(q.p10, 0.001), Math.max(q.p25, 0.001), Math.max(q.p50, 0.001), Math.max(q.p75, 0.001), Math.max(q.p90, 0.001)]
        }),
        itemStyle: { color: 'rgba(255,121,0,0.18)', borderColor: '#FF7900' },
      },
      {
        type: 'scatter',
        name: t.data.mean,
        symbol: 'diamond',
        symbolSize: 9,
        itemStyle: { color: '#2463C9' },
        data: keys.map((k) => [dists[k].mean_mb, k]),
      },
    ],
  }
}

function histOption(dists: Record<string, UsageDist>, keys: string[]): EChartsOption {
  const edges = dists[keys[0]]?.histogram.edges_mb ?? []
  const mids = edges.slice(0, -1).map((e, i) => Math.sqrt(Math.max(e, 1e-6) * edges[i + 1]))
  return {
    tooltip: { trigger: 'axis' },
    legend: { top: 0, type: 'scroll' },
    grid: { left: 56, right: 16, top: 36, bottom: 40 },
    xAxis: { type: 'category', data: mids.map((m) => fmtNum(m, m < 1 ? 3 : 0)), name: 'MB', nameLocation: 'middle', nameGap: 26 },
    yAxis: { type: 'value', name: t.data.pctDeviceDays },
    series: keys.map((k, i) => {
      const c = dists[k].histogram.counts
      const total = c.reduce((a, b) => a + b, 0) || 1
      return { name: k, type: 'line', smooth: true, showSymbol: false, areaStyle: { opacity: 0.08 }, itemStyle: { color: colorFor(i) }, data: c.map((x) => +((100 * x) / total).toFixed(2)) }
    }),
  }
}

export function DevicesPanel({ dataset }: { dataset: Dataset }) {
  const q = useDevicesSummary(dataset.id, dataset.has_raw !== false)
  const [by, setBy] = useState<'device' | 'service'>('device')
  const [histKey, setHistKey] = useState('')

  const dists = q.data ? (by === 'device' ? q.data.usage_mb_per_device_day.by_device_type : q.data.usage_mb_per_device_day.by_service_type) : null
  const rates = q.data ? (by === 'device' ? q.data.mb_per_active_minute.by_device_type : q.data.mb_per_active_minute.by_service_type) : null
  const box = useMemo(() => (dists ? boxOption(dists) : null), [dists])
  const keys = dists ? Object.keys(dists) : []
  const hist = useMemo(() => (dists ? histOption(dists, histKey && dists[histKey] ? [histKey] : Object.keys(dists)) : null), [dists, histKey])
  const rateOpt = useMemo<EChartsOption | null>(() => {
    if (!rates) return null
    const ks = Object.keys(rates).sort((a, b) => rates[b] - rates[a])
    return {
      tooltip: { trigger: 'axis', valueFormatter: (v) => `${fmtNum(v as number)} MB/min` },
      grid: { left: 90, right: 32, top: 8, bottom: 32 },
      yAxis: { type: 'category', data: ks, inverse: true },
      xAxis: { type: 'value', name: t.data.mbPerActiveMin, nameLocation: 'middle', nameGap: 22 },
      series: [{ type: 'bar', data: ks.map((k) => rates[k]), itemStyle: { color: '#FF7900', borderRadius: [0, 3, 3, 0] }, label: { show: true, position: 'right', formatter: (p) => fmtNum(p.value as number) } }],
    }
  }, [rates])

  if (dataset.has_raw === false) return <Empty>{t.data.devicesMissing}</Empty>
  if (q.isLoading) return <Loading label={t.data.devicesSlow} />
  if (q.error) return isApiError(q.error) && q.error.status === 404 ? <Empty>{t.data.devicesMissing}</Empty> : <ErrorState error={q.error} onRetry={() => q.refetch()} />
  if (!q.data || !dists) return null

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-muted-foreground">
          {t.data.devicesIntro} {q.data.sample_files.join(', ')} · {fmtInt(q.data.n_rows)} {t.home.rows}. {q.data.note}
        </p>
        <Tabs value={by} onValueChange={(v) => { setBy(v as 'device' | 'service'); setHistKey('') }}>
          <TabsList>
            <TabsTrigger value="device">{t.data.byDeviceType}</TabsTrigger>
            <TabsTrigger value="service">{t.data.byServiceType}</TabsTrigger>
          </TabsList>
        </Tabs>
      </div>
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>{t.data.usagePerDay}</CardTitle>
            <CardDescription>{t.data.boxHint}</CardDescription>
          </CardHeader>
          <CardContent>{box ? <Chart option={box} height={Math.max(220, keys.length * 44)} /> : <ChartSkeleton />}</CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>{t.data.mbPerMinute}</CardTitle>
            <CardDescription>{t.data.rateHint}</CardDescription>
          </CardHeader>
          <CardContent>{rateOpt && <Chart option={rateOpt} height={Math.max(220, keys.length * 44)} />}</CardContent>
        </Card>
        <Card>
          <CardHeader>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <CardTitle>{t.data.distribution}</CardTitle>
              <Select className="w-44" value={histKey} onValueChange={setHistKey} options={[{ value: '', label: t.common.all }, ...keys.map((k) => ({ value: k, label: k }))]} />
            </div>
          </CardHeader>
          <CardContent>{hist && <Chart option={hist} height={280} />}</CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>{t.data.usagePerDay}</CardTitle>
          </CardHeader>
          <CardContent className="p-0">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>{by === 'device' ? 'device_type' : 'service_type'}</TableHead>
                  <TableHead className="text-right">{t.data.deviceDays}</TableHead>
                  <TableHead className="text-right">{t.data.mean}</TableHead>
                  <TableHead className="text-right">p10</TableHead>
                  <TableHead className="text-right">{t.data.median}</TableHead>
                  <TableHead className="text-right">p90</TableHead>
                  <TableHead className="text-right">MB/min</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {keys.map((k) => (
                  <TableRow key={k}>
                    <TableCell className="font-medium">{k}</TableCell>
                    <TableCell className="tabular text-right">{fmtInt(dists[k].n_device_days)}</TableCell>
                    <TableCell className="tabular text-right">{fmtNum(dists[k].mean_mb, 1)}</TableCell>
                    <TableCell className="tabular text-right">{fmtNum(dists[k].percentiles_mb.p10, 2)}</TableCell>
                    <TableCell className="tabular text-right">{fmtNum(dists[k].percentiles_mb.p50, 1)}</TableCell>
                    <TableCell className="tabular text-right">{fmtNum(dists[k].percentiles_mb.p90, 1)}</TableCell>
                    <TableCell className="tabular text-right">{fmtNum(rates?.[k], 2)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      </div>
    </div>
  )
}
