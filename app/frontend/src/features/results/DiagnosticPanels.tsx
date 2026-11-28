import { useMemo, useState, type ReactNode } from 'react'
import type { Diagnostics, LeaderboardRow } from '@/api/types'
import { Chart } from '@/components/Chart'
import { Empty } from '@/components/States'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Select } from '@/components/ui/select'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Badge } from '@/components/ui/badge'
import { fmt, label, t } from '@/i18n'
import { useTheme } from '@/hooks/useTheme'
import { fmtNum, fmtSeconds, FREQ_SECONDS } from '@/lib/format'
import { fmtMetric } from '@/lib/metrics'
import { cn } from '@/lib/utils'
import {
  biasBarOption,
  calendarHeatmapOption,
  calibrationOption,
  horizonLineOption,
  maseBoxOption,
  paretoOption,
  perOriginOption,
  pinballOption,
  rankOption,
  residualOption,
  winMatrixOption,
} from './charts'
import { horizonConfounded } from './insights'
import { modelColor } from './palette'

interface PanelProps {
  diag: Diagnostics
  models: string[]
  baseline: string
}

export function ChartCard({ title, hint, action, children, className }: { title: ReactNode; hint?: ReactNode; action?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <Card className={className}>
      <CardHeader>
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="min-w-0">
            <CardTitle>{title}</CardTitle>
            {hint && <CardDescription>{hint}</CardDescription>}
          </div>
          {action}
        </div>
      </CardHeader>
      <CardContent>{children}</CardContent>
    </Card>
  )
}

export function Toggle<T extends string>({ value, onChange, options }: { value: T; onChange: (v: T) => void; options: { value: T; label: string }[] }) {
  return (
    <div role="group" className="inline-flex rounded-md border border-border p-0.5 text-xs">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          aria-pressed={value === o.value}
          onClick={() => onChange(o.value)}
          className={cn('cursor-pointer rounded px-2 py-1 font-medium', value === o.value ? 'bg-primary text-primary-foreground' : 'text-muted-foreground hover:text-foreground')}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}

const Swatch = ({ m }: { m: string }) => <span aria-hidden className="inline-block size-2.5 shrink-0 rounded-full" style={{ background: modelColor(m) }} />

const heat = (n: number) => Math.max(200, n * 24 + 100)

// --------------------------------------------------------------------------- error structure

export function ErrorsPanel({ diag, models, baseline }: PanelProps) {
  const { dark } = useTheme()
  const [hzMetric, setHzMetric] = useState<'mase' | 'mae' | 'bias' | 'coverage'>('mase')
  const [mode, setMode] = useState<'abs' | 'rel'>('abs')
  const stepHours = (FREQ_SECONDS[diag.freq ?? 'h'] ?? 3600) / 3600
  const hz = useMemo(() => horizonLineOption(diag.by_horizon, hzMetric, models, stepHours), [diag, hzMetric, models, stepHours])
  const hour = useMemo(() => calendarHeatmapOption(diag.by_hour, 'hour', models, baseline, mode, dark), [diag, models, baseline, mode, dark])
  const wd = useMemo(() => calendarHeatmapOption(diag.by_weekday, 'weekday', models, baseline, mode, dark), [diag, models, baseline, mode, dark])
  const orig = useMemo(() => perOriginOption(diag.per_origin, models), [diag, models])
  const modeToggle = (
    <Toggle
      value={mode}
      onChange={setMode}
      options={[
        { value: 'abs', label: t.resultsX.absolute },
        { value: 'rel', label: t.resultsX.relative },
      ]}
    />
  )
  const nWeekdays = new Set(diag.by_weekday.map((r) => r.weekday)).size
  const conf = horizonConfounded(diag)
  return (
    <div className="grid gap-4 xl:grid-cols-2">
      <ChartCard
        title={t.resultsX.horizonTitle}
        hint={conf != null ? `${t.resultsX.horizonHint} ${fmt(t.resultsX.f.confounded, { h: String(conf).padStart(2, '0') })}` : t.resultsX.horizonHint}
        action={<Select className="w-44" aria-label={t.common.metric} value={hzMetric} onValueChange={(v) => setHzMetric(v as typeof hzMetric)} options={(['mase', 'mae', 'bias', 'coverage'] as const).map((m) => ({ value: m, label: t.resultsX.horizonMetric[m] }))} />}
      >
        <Chart option={hz} height={340} />
      </ChartCard>
      <ChartCard title={t.resultsX.originTitle} hint={t.resultsX.originHint}>
        <Chart option={orig} height={340} />
      </ChartCard>
      <ChartCard title={t.resultsX.hourTitle} hint={mode === 'rel' ? t.resultsX.relHint : t.resultsX.calendarHint} action={modeToggle} className="xl:col-span-2">
        <Chart option={hour} height={heat(models.length)} />
      </ChartCard>
      {nWeekdays > 1 && (
        <ChartCard title={t.resultsX.weekdayTitle} hint={mode === 'rel' ? t.resultsX.relHint : t.resultsX.calendarHint} action={modeToggle} className="xl:col-span-2">
          <Chart option={wd} height={heat(models.length)} />
        </ChartCard>
      )}
    </div>
  )
}

// --------------------------------------------------------------------------- uncertainty

export function UncertaintyPanel({ diag, models }: PanelProps) {
  const { dark } = useTheme()
  const cal = useMemo(() => calibrationOption(diag.calibration, models, dark), [diag, models, dark])
  const pb = useMemo(() => pinballOption(diag.calibration, models), [diag, models])
  const rows = models.map((m) => diag.calibration.find((r) => r.model === m)).filter((r) => r != null)
  return (
    <div className="grid gap-4 xl:grid-cols-2">
      <ChartCard title={t.resultsX.calibrationTitle} hint={t.resultsX.calibrationHint}>
        <Chart option={cal} height={Math.max(220, models.length * 30 + 70)} />
      </ChartCard>
      <ChartCard title={t.resultsX.pinballTitle} hint={t.resultsX.pinballHint}>
        <Chart option={pb} height={Math.max(260, models.length * 30 + 70)} />
      </ChartCard>
      <Card className="xl:col-span-2">
        <CardHeader>
          <CardTitle>{t.resultsX.calTable}</CardTitle>
        </CardHeader>
        <CardContent className="p-0">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>{t.common.model}</TableHead>
                <TableHead className="text-right">{t.resultsX.kpi.coverage}</TableHead>
                <TableHead className="text-right">{t.resultsX.belowP10}</TableHead>
                <TableHead className="text-right">{t.resultsX.below50}</TableHead>
                <TableHead className="text-right">{t.resultsX.aboveP90}</TableHead>
                <TableHead className="text-right">{t.metrics.pinball}</TableHead>
                <TableHead className="text-right">{t.resultsX.width}</TableHead>
                <TableHead className="text-right">{t.resultsX.relWidth}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {rows.map((r) => {
                const off = r.coverage != null ? Math.abs(r.coverage - 0.8) : null
                return (
                  <TableRow key={r.model}>
                    <TableCell>
                      <span className="inline-flex items-center gap-1.5 font-medium">
                        <Swatch m={r.model} />
                        {r.model}
                      </span>
                    </TableCell>
                    <TableCell className={cn('tabular text-right font-medium', off == null ? '' : off <= 0.05 ? 'text-success' : 'text-warning')}>{fmtMetric('coverage', r.coverage)}</TableCell>
                    <TableCell className="tabular text-right">{fmtMetric('coverage', r.below_p10)}</TableCell>
                    <TableCell className="tabular text-right">{fmtMetric('coverage', r.below_p50)}</TableCell>
                    <TableCell className="tabular text-right">{fmtMetric('coverage', r.above_p90)}</TableCell>
                    <TableCell className="tabular text-right">{fmtNum(r.pinball, 1)}</TableCell>
                    <TableCell className="tabular text-right">{fmtNum(r.mean_width, 0)}</TableCell>
                    <TableCell className="tabular text-right">{fmtNum(r.rel_width, 2)}</TableCell>
                  </TableRow>
                )
              })}
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </div>
  )
}

// --------------------------------------------------------------------------- robustness

export function RobustnessPanel({ diag, models }: PanelProps) {
  const { dark } = useTheme()
  const rk = useMemo(() => rankOption(diag.ranks, models, dark), [diag, models, dark])
  const win = useMemo(() => winMatrixOption(diag.win_rate, models, dark), [diag, models, dark])
  const box = useMemo(() => maseBoxOption(diag.cells.per_model, models, 'mase'), [diag, models])
  const top = diag.models.find((m) => m.model !== diag.baseline)?.model
  return (
    <div className="grid gap-4 xl:grid-cols-2">
      <ChartCard title={t.resultsX.rankTitle} hint={fmt(t.resultsX.rankHint, { n: diag.ranks.n_units })}>
        <Chart option={rk} height={Math.max(240, models.length * 30 + 70)} />
      </ChartCard>
      <ChartCard title={t.resultsX.winTitle} hint={t.resultsX.winHint}>
        <Chart option={win} height={Math.max(280, models.length * 28 + 130)} />
      </ChartCard>
      <ChartCard title={t.resultsX.cellBoxTitle}>
        <Chart option={box} height={340} />
      </ChartCard>
      <Card>
        <CardHeader>
          <CardTitle>{t.resultsX.worstTitle}</CardTitle>
          <CardDescription>{t.resultsX.worstHint}</CardDescription>
        </CardHeader>
        <CardContent className="max-h-[340px] overflow-y-auto p-0">
          {!diag.cells.worst.length ? (
            <Empty className="m-4" />
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>{t.common.cell}</TableHead>
                  <TableHead>{t.segmentDim.area_type}</TableHead>
                  <TableHead className="text-right">{t.resultsX.medianMase}</TableHead>
                  <TableHead>{t.resultsX.bestOnCell}</TableHead>
                  <TableHead className="text-right">{top ? `${t.resultsX.topModel}` : ''}</TableHead>
                  <TableHead className="text-right">{t.results.baseline}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {diag.cells.worst.map((c) => (
                  <TableRow key={c.cell_id}>
                    <TableCell className="font-medium">{c.cell_id}</TableCell>
                    <TableCell>{label(t.area, c.area_type)}</TableCell>
                    <TableCell className={cn('tabular text-right font-medium', (c.median_mase ?? 0) >= 1 && 'text-destructive')}>{fmtMetric('mase', c.median_mase)}</TableCell>
                    <TableCell>
                      <span className="inline-flex items-center gap-1.5 text-xs">
                        <Swatch m={c.best_model} />
                        {c.best_model} <span className="tabular text-muted-foreground">{fmtMetric('mase', c.best_mase)}</span>
                      </span>
                    </TableCell>
                    <TableCell className="tabular text-right">{fmtMetric('mase', c.top_model_mase)}</TableCell>
                    <TableCell className="tabular text-right">{fmtMetric('mase', c.baseline_mase)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>
    </div>
  )
}

// --------------------------------------------------------------------------- bias

export function BiasPanel({ diag, models }: PanelProps) {
  const [pct, setPct] = useState(false)
  const bar = useMemo(() => biasBarOption(diag.bias.summary, models), [diag, models])
  const res = useMemo(() => residualOption(diag.bias.by_actual, models, pct), [diag, models, pct])
  return (
    <div className="grid gap-4 xl:grid-cols-2">
      <ChartCard title={t.resultsX.biasTitle} hint={t.resultsX.biasHint}>
        <Chart option={bar} height={Math.max(220, models.length * 30 + 60)} />
      </ChartCard>
      <ChartCard
        title={t.resultsX.residualTitle}
        hint={t.resultsX.residualHint}
        action={
          <Toggle
            value={pct ? 'pct' : 'abs'}
            onChange={(v) => setPct(v === 'pct')}
            options={[
              { value: 'abs', label: 'MB' },
              { value: 'pct', label: t.resultsX.showPct },
            ]}
          />
        }
      >
        <Chart option={res} height={340} />
      </ChartCard>
    </div>
  )
}

// --------------------------------------------------------------------------- cost

export function CostPanel({ diag, models, rows }: PanelProps & { rows: LeaderboardRow[] }) {
  const { dark } = useTheme()
  const rt = useMemo(() => diag.runtime.filter((r) => models.includes(r.model)), [diag, models])
  const opt = useMemo(() => paretoOption(rt, dark), [rt, dark])
  const lb = new Map(rows.map((r) => [r.model, r]))
  const sorted = [...rt].sort((a, b) => (a.mase ?? Infinity) - (b.mase ?? Infinity))
  return (
    <div className="grid gap-4 xl:grid-cols-5">
      <ChartCard title={t.resultsX.paretoTitle} hint={t.resultsX.paretoHint} className="xl:col-span-3">
        <Chart option={opt} height={400} />
      </ChartCard>
      <Card className="xl:col-span-2">
        <CardContent className="p-0">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>{t.common.model}</TableHead>
                <TableHead className="text-right">MASE</TableHead>
                <TableHead className="text-right">{t.metrics.fit_time}</TableHead>
                <TableHead className="text-right">{t.metrics.predict_time}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {sorted.map((r) => (
                <TableRow key={r.model}>
                  <TableCell>
                    <span className="inline-flex flex-wrap items-center gap-1.5 font-medium">
                      <Swatch m={r.model} />
                      {r.model}
                      {r.pareto && <Badge variant="success">{t.resultsX.pareto}</Badge>}
                    </span>
                  </TableCell>
                  <TableCell className="tabular text-right">{fmtMetric('mase', r.mase)}</TableCell>
                  <TableCell className="tabular text-right">{fmtSeconds(lb.get(r.model)?.fit_time)}</TableCell>
                  <TableCell className="tabular text-right">{fmtSeconds(lb.get(r.model)?.predict_time)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </div>
  )
}
