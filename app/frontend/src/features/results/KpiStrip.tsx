import type { ReactNode } from 'react'
import { CheckCircle2, Info, TriangleAlert } from 'lucide-react'
import type { CovariateGainRow, Diagnostics, LeaderboardRow } from '@/api/types'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { fmt, t } from '@/i18n'
import { fmtPct, fmtSeconds } from '@/lib/format'
import { fmtMetric } from '@/lib/metrics'
import { cn } from '@/lib/utils'
import { buildFindings, computeKpis, type FindingTone } from './insights'
import { modelColor } from './palette'

type Tone = 'good' | 'bad' | 'warn' | 'neutral'

const TONE: Record<Tone, string> = {
  good: 'text-success',
  bad: 'text-destructive',
  warn: 'text-warning',
  neutral: 'text-foreground',
}

/** One KPI: label, big value, small hint. Local to the results page. */
export function ResultTile({ label, value, hint, tone = 'neutral', swatch, title }: { label: string; value: ReactNode; hint?: ReactNode; tone?: Tone; swatch?: string; title?: string }) {
  return (
    <div className="flex min-w-0 flex-col gap-0.5 rounded-lg border border-border bg-card px-3 py-2.5" title={title}>
      <span className="truncate text-[11px] font-medium uppercase tracking-wide text-muted-foreground">{label}</span>
      <span className={cn('flex min-w-0 items-center gap-1.5 truncate text-lg font-semibold tabular leading-tight', TONE[tone])}>
        {swatch && <span aria-hidden className="size-2.5 shrink-0 rounded-full" style={{ background: swatch }} />}
        <span className="truncate">{value}</span>
      </span>
      {hint && <span className="truncate text-xs text-muted-foreground">{hint}</span>}
    </div>
  )
}

export function KpiStrip({ rows, baseline, runtimeSec }: { rows: LeaderboardRow[]; baseline: string; runtimeSec?: number | null }) {
  const k = computeKpis(rows, runtimeSec)
  const b = k.best
  if (!b) return null
  const covDiff = b.coverage != null ? b.coverage - 0.8 : null
  return (
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 xl:grid-cols-6">
      <ResultTile label={t.resultsX.kpi.best} value={b.model} swatch={modelColor(b.model, b.family)} hint={fmt(t.resultsX.kpi.bestHint, { mase: fmtMetric('mase', b.mase) })} title={b.model} />
      <ResultTile
        label={t.resultsX.kpi.skill}
        value={fmtPct(b.skill)}
        tone={b.skill == null ? 'neutral' : b.skill > 0 ? 'good' : 'bad'}
        hint={fmt(t.resultsX.kpi.skillHint, { baseline })}
      />
      <ResultTile
        label={t.resultsX.kpi.coverage}
        value={fmtMetric('coverage', b.coverage)}
        tone={covDiff == null ? 'neutral' : Math.abs(covDiff) <= 0.05 ? 'good' : 'warn'}
        hint={`${t.resultsX.kpi.coverageHint}${covDiff != null ? ` (${covDiff >= 0 ? '+' : '−'}${Math.abs(covDiff * 100).toFixed(1)} pp)` : ''}`}
      />
      <ResultTile
        label={t.resultsX.kpi.beat}
        value={`${k.nBeat} / ${k.nModels}`}
        tone={k.nBeat === k.nModels ? 'good' : k.nBeat === 0 ? 'bad' : 'warn'}
        hint={t.resultsX.kpi.beatHint}
      />
      <ResultTile label={t.resultsX.kpi.runtime} value={fmtSeconds(k.totalRuntime)} hint={fmt(t.resultsX.kpi.runtimeHint, { m: fmtSeconds(k.medianRuntime) })} />
      {k.efficient ? (
        <ResultTile
          label={t.resultsX.kpi.efficient}
          value={k.efficient.model}
          swatch={modelColor(k.efficient.model)}
          hint={fmt(t.resultsX.kpi.efficientHint, { t: fmtSeconds(k.efficient.runtime) })}
          title={k.efficient.model}
        />
      ) : (
        <ResultTile label={t.resultsX.kpi.efficient} value="—" />
      )}
    </div>
  )
}

const ICON: Record<FindingTone, ReactNode> = {
  good: <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-success" aria-hidden />,
  bad: <TriangleAlert className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />,
  neutral: <Info className="mt-0.5 size-4 shrink-0 text-info" aria-hidden />,
}

export function KeyFindings({ rows, gain, baseline, diag, labels }: { rows: LeaderboardRow[]; gain: CovariateGainRow[]; baseline: string; diag?: Diagnostics | null; labels?: Record<string, string> }) {
  const items = buildFindings(rows, gain, baseline, diag, labels)
  if (!items.length) return null
  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle>{t.resultsX.findingsTitle}</CardTitle>
        <CardDescription>{t.resultsX.findingsHint}</CardDescription>
      </CardHeader>
      <CardContent>
        <ul className="grid gap-x-6 gap-y-1.5 text-sm lg:grid-cols-2">
          {items.map((f, i) => (
            <li key={i} className="flex gap-2">
              {ICON[f.tone]}
              <span>{f.text}</span>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  )
}
