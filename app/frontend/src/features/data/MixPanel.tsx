import { useMemo, useState } from 'react'
import type { EChartsOption } from 'echarts'
import { isApiError } from '@/api/client'
import { Chart } from '@/components/Chart'
import { ChartSkeleton, ErrorState } from '@/components/States'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { fmt, t } from '@/i18n'
import { colorFor } from '@/lib/chart'
import { fmtNum } from '@/lib/format'
import { useVizMix, type MixData } from './vizApi'

const ORDER_DEV = ['smartphone', 'tablet', 'router', 'iot']
const ORDER_SVC = ['video', 'social', 'web', 'messaging', 'gaming', 'fwa_mixed', 'telemetry']

function stackedOption(hours: number[], groups: Record<string, number[]>, order: string[], share: boolean, days: number): EChartsOption {
  const keys = [...order.filter((k) => k in groups), ...Object.keys(groups).filter((k) => !order.includes(k))]
  const totals = hours.map((_, h) => keys.reduce((a, k) => a + (groups[k][h] ?? 0), 0) || 1)
  return {
    tooltip: { trigger: 'axis', valueFormatter: (v) => (share ? `${fmtNum(v as number, 1)} %` : `${fmtNum(v as number, 1)} GB`) },
    legend: { top: 0, type: 'scroll' },
    grid: { left: 60, right: 16, top: 40, bottom: 44 },
    xAxis: { type: 'category', data: hours.map(String), name: t.data.hour, nameLocation: 'middle', nameGap: 26 },
    yAxis: { type: 'value', max: share ? 100 : undefined, name: share ? '%' : t.dataX.gbPerDay, nameGap: 12 },
    series: keys.map((k, i) => ({
      name: k,
      type: 'bar' as const,
      stack: 'mix',
      barCategoryGap: '15%',
      itemStyle: { color: colorFor(i) },
      data: hours.map((_, h) => (share ? ((groups[k][h] ?? 0) / totals[h]) * 100 : (groups[k][h] ?? 0) / 1000 / Math.max(1, days))),
    })),
  }
}

function shares(groups: Record<string, number[]>): [string, number][] {
  const tot = Object.entries(groups).map(([k, v]) => [k, v.reduce((a, b) => a + b, 0)] as [string, number])
  const sum = tot.reduce((a, [, v]) => a + v, 0) || 1
  return tot.map(([k, v]) => [k, (v / sum) * 100] as [string, number]).sort((a, b) => b[1] - a[1])
}

export function MixPanel({ datasetId }: { datasetId: string }) {
  const q = useVizMix(datasetId)
  const [share, setShare] = useState(false)
  const d: MixData | undefined = q.data
  const dev = useMemo(() => (d ? stackedOption(d.hours, d.by_device_type, ORDER_DEV, share, d.n_days) : null), [d, share])
  const svc = useMemo(() => (d ? stackedOption(d.hours, d.by_service_type, ORDER_SVC, share, d.n_days) : null), [d, share])
  if (q.error) return isApiError(q.error) && q.error.status === 404 ? null : <ErrorState error={q.error} onRetry={() => q.refetch()} />
  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-end justify-between gap-2">
          <div>
            <CardTitle>{t.dataX.mixTitle}</CardTitle>
            <CardDescription>{d ? fmt(t.dataX.mixHint, { files: d.sample_files.join(', ') }) : t.dataX.mixHint0}</CardDescription>
          </div>
          <Tabs value={share ? 'share' : 'abs'} onValueChange={(v) => setShare(v === 'share')}>
            <TabsList>
              <TabsTrigger value="abs">{t.dataX.mixAbs}</TabsTrigger>
              <TabsTrigger value="share">{t.dataX.mixShare}</TabsTrigger>
            </TabsList>
          </Tabs>
        </div>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <div>
            <div className="mb-1 text-sm font-medium">{t.dataX.byDevice}</div>
            {dev ? <Chart option={dev} height={300} /> : <ChartSkeleton height={300} />}
          </div>
          <div>
            <div className="mb-1 text-sm font-medium">{t.dataX.byService}</div>
            {svc ? <Chart option={svc} height={300} /> : <ChartSkeleton height={300} />}
          </div>
        </div>
        {d && (
          <div className="grid grid-cols-1 gap-2 text-xs text-muted-foreground sm:grid-cols-2">
            <p>
              <b>{t.dataX.shareTotal}</b> {shares(d.by_device_type).map(([k, v]) => `${k} ${fmtNum(v, 1)} %`).join(' · ')}
            </p>
            <p>{shares(d.by_service_type).map(([k, v]) => `${k} ${fmtNum(v, 1)} %`).join(' · ')}</p>
          </div>
        )}
      </CardContent>
    </Card>
  )
}
