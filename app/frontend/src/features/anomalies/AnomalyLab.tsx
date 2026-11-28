import { useMemo, useState } from 'react'
import type { EChartsOption } from 'echarts'
import { Chart } from '@/components/Chart'
import { Kpi } from '@/components/Kpi'
import { ChartSkeleton, Empty, ErrorState, Loading } from '@/components/States'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Select } from '@/components/ui/select'
import { Alert } from '@/components/ui/misc'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { fmt, t } from '@/i18n'
import { PALETTE } from '@/lib/chart'
import { fmtInt, fmtNum, fmtPct, fmtTs, parseTs } from '@/lib/format'
import {
  useAnomalyDetections,
  useAnomalySeries,
  useAnomalySummary,
  type AnomalySummary,
  type DetLabel,
  type Detection,
  type Win,
} from './anomalyApi'

const RED = '#D92D20'
const GREY = '#8A8F98'
const BLUE = '#2463C9'
const ORANGE = '#FF7900'
const HOUR = 3600_000

const pct = (x: number | null | undefined) => (x == null ? '—' : fmtPct(x, 1))

const labelText = (l: DetLabel) => (l === 'TP' ? t.anomaly.labelTP : l === 'FP' ? t.anomaly.labelFP : t.anomaly.labelExplained)
const labelVariant = (l: DetLabel) => (l === 'TP' ? 'success' : l === 'FP' ? 'destructive' : 'info')

function prOption(s: AnomalySummary, det: string, idx: number): EChartsOption {
  const keys = Object.keys(s.detectors)
  return {
    tooltip: {
      trigger: 'item',
      formatter: (p: unknown) => {
        const d = (p as { data: { value: number[]; thr: number; name: string } }).data
        return `<b>${d.name}</b><br/>${t.anomaly.threshold}: ${fmtNum(d.thr, 2)}<br/>${t.anomaly.recall}: ${pct(d.value[0])}<br/>${t.anomaly.precision}: ${pct(d.value[1])}`
      },
    },
    legend: { top: 0, type: 'scroll' },
    grid: { left: 52, right: 16, top: 60, bottom: 44 },
    xAxis: { type: 'value', name: t.anomaly.recall, nameLocation: 'middle', nameGap: 28, min: 0, max: 1, axisLabel: { formatter: (v: number) => `${Math.round(v * 100)}%` } },
    yAxis: { type: 'value', name: t.anomaly.precision, min: 0, max: 1, axisLabel: { formatter: (v: number) => `${Math.round(v * 100)}%` } },
    series: keys.map((k, i) => {
      const d = s.detectors[k]
      const pts = d.sweep_test
        .map((p, j) => ({ p, j }))
        .filter(({ p }) => p.precision != null && p.recall != null)
        .map(({ p, j }) => ({
          value: [p.recall as number, p.precision as number],
          thr: p.threshold,
          name: d.label,
          ...(k === det && j === idx ? { symbolSize: 14, itemStyle: { color: '#fff', borderColor: PALETTE[i], borderWidth: 3 } } : {}),
        }))
      return { name: d.label, type: 'line' as const, data: pts, symbolSize: 5, lineStyle: { width: 1.6 }, itemStyle: { color: PALETTE[i] }, color: PALETTE[i] }
    }),
  }
}

function toAreas(ws: Win[], color: string, name: string) {
  return ws.map((w) => [{ xAxis: parseTs(w.start), name, itemStyle: { color, opacity: 0.18 } }, { xAxis: parseTs(w.end) }])
}

const iso = (ms: number) => new Date(ms).toISOString().slice(0, 19)

export function AnomalyLab({ datasetId }: { datasetId: string }) {
  const sum = useAnomalySummary(datasetId)
  const s = sum.data
  const [detOverride, setDet] = useState<string | null>(null)
  const [idxOverride, setIdx] = useState<number | null>(null)
  const [labelF, setLabelF] = useState('')
  const [selected, setSel] = useState<{ det: string; d: Detection } | null>(null)

  const det = detOverride ?? s?.best ?? 'seasonal_z'
  const dsum = s?.detectors[det]
  const grid = useMemo(() => dsum?.sweep_test.map((p) => p.threshold) ?? [], [dsum])
  const defIdx = useMemo(() => {
    const i = dsum ? grid.findIndex((v) => v === dsum.threshold) : -1
    return i < 0 ? 0 : i
  }, [dsum, grid])
  const idx = Math.min(idxOverride ?? defIdx, Math.max(0, grid.length - 1))
  const thr = grid[idx]
  const pt = dsum?.sweep_test[idx]
  const isDefault = idx === defIdx

  const dets = useAnomalyDetections(datasetId, det, thr, labelF, !!s && thr != null)
  const rows = dets.data?.detections ?? []
  const shown = selected && selected.det === det ? selected.d : null

  const pad = 72 * HOUR
  const ser = useAnomalySeries(
    datasetId,
    shown?.cell_id,
    det,
    thr,
    shown ? iso(parseTs(shown.start) - pad) : undefined,
    shown ? iso(parseTs(shown.end) + pad) : undefined,
  )

  const pr = useMemo(() => (s ? prOption(s, det, idx) : null), [s, det, idx])
  const detail = useMemo<EChartsOption | null>(() => {
    const d = ser.data
    if (!d) return null
    const ts = d.timestamps.map(parseTs)
    const line = (v: (number | null)[]) => v.map((y, i) => [ts[i], y])
    const areas = [
      ...toAreas(d.truth_anomalies, RED, t.anomaly.anomalyWindow),
      ...toAreas(d.truth_outages, GREY, t.anomaly.outageWindow),
      ...toAreas(d.events, BLUE, t.anomaly.eventWindow),
    ]
    return {
      tooltip: { trigger: 'axis', valueFormatter: (v: unknown) => (typeof v === 'number' ? fmtNum(v, 0) : '—') },
      legend: { top: 0 },
      grid: { left: 60, right: 16, top: 36, bottom: 40 },
      dataZoom: [{ type: 'inside' }],
      xAxis: { type: 'time' },
      yAxis: { type: 'value', name: 'MB', scale: true },
      series: [
        { name: t.anomaly.upper, type: 'line', data: line(d.upper), showSymbol: false, lineStyle: { width: 1, type: 'dashed', color: ORANGE }, itemStyle: { color: ORANGE } },
        { name: t.anomaly.expected, type: 'line', data: line(d.expected), showSymbol: false, lineStyle: { width: 1.4, color: ORANGE }, itemStyle: { color: ORANGE } },
        {
          name: t.anomaly.actual,
          type: 'line',
          data: line(d.actual),
          showSymbol: false,
          lineStyle: { width: 1.8 },
          itemStyle: { color: BLUE },
          markArea: { silent: true, data: areas as never, label: { show: false } },
        },
      ],
    }
  }, [ser.data])

  if (sum.error) {
    const st = (sum.error as { status?: number }).status
    return st === 404 ? <Empty>{t.anomaly.noGroundTruth}</Empty> : <ErrorState error={sum.error} onRetry={() => sum.refetch()} />
  }
  if (!s || !dsum || !pt) return <Loading label={t.anomaly.loadingFirst} />

  const best = s.detectors[s.best]
  const pick = (k: string) => {
    setDet(k)
    setIdx(null)
  }
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end gap-3">
        <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
          {t.anomaly.detector}
          <Select
            className="w-full sm:w-60"
            value={det}
            aria-label={t.anomaly.detector}
            onValueChange={pick}
            options={Object.entries(s.detectors).map(([k, d]) => ({ value: k, label: k === s.best ? `${d.label} (best)` : d.label }))}
          />
        </label>
        <label className="flex min-w-0 flex-1 sm:min-w-60 flex-col gap-1 text-xs font-medium text-muted-foreground">
          <span className="flex items-center justify-between">
            <span title={t.anomaly.thresholdHint}>
              {t.anomaly.threshold}: <span className="tabular-nums text-foreground">{fmtNum(thr, 2)}</span> {det === 'iforest' ? '' : t.anomaly.scoreUnit}
            </span>
            {!isDefault && (
              <Button size="sm" variant="ghost" onClick={() => setIdx(null)}>
                {t.anomaly.useDefault}
              </Button>
            )}
          </span>
          <input
            type="range"
            min={0}
            max={Math.max(0, grid.length - 1)}
            step={1}
            value={idx}
            onChange={(e) => setIdx(+e.target.value)}
            aria-label={t.anomaly.threshold}
            className="accent-[#FF7900]"
          />
        </label>
      </div>
      {det === 'iforest' && <p className="text-xs text-muted-foreground">{t.anomaly.iforestHint}</p>}
      {det === 'per_device_z' && <p className="text-xs text-muted-foreground">{t.anomaly.perDeviceHint}</p>}
      {det === 'combined' && <p className="text-xs text-muted-foreground">{t.anomaly.combinedHint}</p>}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Kpi label={t.anomaly.precision} value={pct(pt.precision)} sub={`${dsum.label}, ${t.anomaly.testHalf}`} help={t.anomaly.precisionHelp} />
        <Kpi
          label={t.anomaly.recall}
          value={pct(pt.recall)}
          sub={fmt('{a}/{b}', { a: Math.round((pt.recall ?? 0) * dsum.test.n_truth), b: dsum.test.n_truth })}
          help={t.anomaly.recallHelp}
        />
        <Kpi label={t.anomaly.f1} value={pt.f1 == null ? '—' : fmtNum(pt.f1, 2)} sub={`${t.anomaly.bestDetector}: ${best.label}`} help={t.anomaly.f1Help} />
        <Kpi
          label={t.anomaly.alertsPerDay}
          value={fmtNum(pt.alerts_per_day, pt.alerts_per_day < 1 ? 2 : 1)}
          sub={fmt('{n} alerts', { n: fmtInt(pt.n_alerts) })}
          help={t.anomaly.alertsHelp}
        />
      </div>

      <Alert variant="warning" title={t.anomaly.caveatTitle}>
        {fmt(t.anomaly.caveat, { n: s.truth.anomalies_test })}
      </Alert>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>{t.anomaly.prTitle}</CardTitle>
            <CardDescription>{t.anomaly.prHint}</CardDescription>
          </CardHeader>
          <CardContent>{pr && <Chart option={pr} height={340} />}</CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>{t.anomaly.outagesTitle}</CardTitle>
            <CardDescription>{t.anomaly.outagesHint}</CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-3">
            <p className="text-sm text-muted-foreground">{fmt(t.anomaly.outageTruth, { n: s.outages.n_truth, h: fmtInt(s.outages.total_outage_hours) })}</p>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>{t.anomaly.detectorCol}</TableHead>
                  <TableHead className="text-right">{t.anomaly.recall}</TableHead>
                  <TableHead className="text-right">{t.anomaly.precision}</TableHead>
                  <TableHead className="text-right">{t.anomaly.alerts}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {(
                  [
                    [t.anomaly.missingData, s.outages.missing_data],
                    [t.anomaly.levelDrop, s.outages.level_drop],
                  ] as const
                ).map(([name, m]) => (
                  <TableRow key={name}>
                    <TableCell className="font-medium">{name}</TableCell>
                    <TableCell className="text-right tabular-nums">{pct(m.recall)}</TableCell>
                    <TableCell className="text-right tabular-nums">{pct(m.precision)}</TableCell>
                    <TableCell className="text-right tabular-nums">{fmtInt(m.n_alerts)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            <p className="text-xs text-muted-foreground">{s.outages.note}</p>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>{t.anomaly.compareTitle}</CardTitle>
          <CardDescription>{t.anomaly.compareHint}</CardDescription>
        </CardHeader>
        <CardContent className="overflow-x-auto p-0">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>{t.anomaly.detectorCol}</TableHead>
                <TableHead className="text-right">{t.anomaly.thresholdCol}</TableHead>
                <TableHead className="text-right">{t.anomaly.precision}</TableHead>
                <TableHead className="text-right">{t.anomaly.precisionStrict}</TableHead>
                <TableHead className="text-right">{t.anomaly.recall}</TableHead>
                <TableHead className="text-right">{t.anomaly.f1}</TableHead>
                <TableHead className="text-right">{t.anomaly.delay}</TableHead>
                <TableHead className="text-right">{t.anomaly.alertsPerDay}</TableHead>
                <TableHead className="text-right">
                  {t.anomaly.tp}/{t.anomaly.fp}/{t.anomaly.explained}
                </TableHead>
                <TableHead className="text-right">{t.anomaly.trainF1}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {Object.entries(s.detectors).map(([k, d]) => (
                <TableRow key={k} className="cursor-pointer" data-state={k === det ? 'selected' : undefined} onClick={() => pick(k)}>
                  <TableCell className="font-medium">
                    {d.label} {k === s.best && <Badge variant="soft">best</Badge>}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">{fmtNum(d.threshold, 2)}</TableCell>
                  <TableCell className="text-right tabular-nums">{pct(d.test.precision)}</TableCell>
                  <TableCell className="text-right tabular-nums">{pct(d.test.precision_strict)}</TableCell>
                  <TableCell className="text-right tabular-nums">{pct(d.test.recall)}</TableCell>
                  <TableCell className="text-right tabular-nums">{d.test.f1 == null ? '—' : fmtNum(d.test.f1, 3)}</TableCell>
                  <TableCell className="text-right tabular-nums">
                    {d.test.mean_delay_h == null ? '—' : `${fmtNum(d.test.mean_delay_h, 1)} ${t.anomaly.delayUnit}`}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">{fmtNum(d.test.alerts_per_day, 2)}</TableCell>
                  <TableCell className="text-right tabular-nums">
                    {d.test.tp}/{d.test.fp}/{d.test.explained}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">{d.train.f1 == null ? '—' : fmtNum(d.train.f1, 3)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <Card>
          <CardHeader>
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div>
                <CardTitle>{t.anomaly.detectionsTitle}</CardTitle>
                <CardDescription>{t.anomaly.detectionsHint}</CardDescription>
              </div>
              <Select
                className="w-full sm:w-56"
                value={labelF}
                aria-label={t.anomaly.match}
                onValueChange={setLabelF}
                options={[
                  { value: '', label: t.anomaly.allLabels },
                  { value: 'TP', label: t.anomaly.labelTP },
                  { value: 'FP', label: t.anomaly.labelFP },
                  { value: 'explained', label: t.anomaly.labelExplained },
                ]}
              />
            </div>
          </CardHeader>
          <CardContent className="p-0">
            {dets.error ? (
              <ErrorState error={dets.error} onRetry={() => dets.refetch()} />
            ) : !dets.data ? (
              <ChartSkeleton height={300} />
            ) : rows.length === 0 ? (
              <Empty>{t.common.empty}</Empty>
            ) : (
              <>
                <p className="px-4 pb-2 text-xs text-muted-foreground">
                  {fmt(t.anomaly.showing, { n: rows.length, total: dets.data.total, tp: dets.data.counts.TP, fp: dets.data.counts.FP, ex: dets.data.counts.explained })}
                </p>
                <div className="max-h-[420px] overflow-y-auto">
                  <Table>
                    <TableHeader className="sticky top-0 bg-card">
                      <TableRow>
                        <TableHead>{t.anomaly.cell}</TableHead>
                        <TableHead>{t.anomaly.time}</TableHead>
                        <TableHead className="text-right">{t.anomaly.hours}</TableHead>
                        <TableHead className="text-right">{t.anomaly.score}</TableHead>
                        <TableHead>{t.anomaly.match}</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {rows.map((r) => (
                        <TableRow
                          key={`${r.cell_id}|${r.start}`}
                          className="cursor-pointer"
                          data-state={shown && shown.cell_id === r.cell_id && shown.start === r.start ? 'selected' : undefined}
                          onClick={() => setSel({ det, d: r })}
                        >
                          <TableCell className="font-medium">{r.cell_id}</TableCell>
                          <TableCell className="tabular-nums">{fmtTs(r.start)}</TableCell>
                          <TableCell className="text-right tabular-nums">{r.hours}</TableCell>
                          <TableCell className="text-right tabular-nums">{fmtNum(r.score, 2)}</TableCell>
                          <TableCell>
                            <Badge variant={labelVariant(r.label)}>{labelText(r.label)}</Badge>
                          </TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </div>
              </>
            )}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>{t.anomaly.detailTitle}</CardTitle>
            <CardDescription>{shown ? `${shown.cell_id} · ${fmtTs(shown.start)}` : t.anomaly.detailHint}</CardDescription>
          </CardHeader>
          <CardContent>
            {!shown ? (
              <Empty>{t.anomaly.selectDetection}</Empty>
            ) : ser.error ? (
              <ErrorState error={ser.error} onRetry={() => ser.refetch()} />
            ) : detail ? (
              <Chart option={detail} height={340} />
            ) : (
              <ChartSkeleton height={340} />
            )}
            {shown && <p className="mt-2 text-xs text-muted-foreground">{t.anomaly.detailHint}</p>}
          </CardContent>
        </Card>
      </div>
    </div>
  )
}
