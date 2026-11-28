import type { ValidationReport as VR } from '@/api/types'
import { Badge } from '@/components/ui/badge'
import { Alert, Stat } from '@/components/ui/misc'
import { t } from '@/i18n'
import { fmtDate, fmtInt, fmtPct } from '@/lib/format'

function shareOf(v: number | Record<string, number> | undefined): string {
  if (v == null) return '—'
  if (typeof v === 'number') return fmtPct(v, 2)
  const vals = Object.values(v).filter((x) => typeof x === 'number')
  if (!vals.length) return fmtPct(0, 2)
  return `max ${fmtPct(Math.max(...vals), 2)}`
}

function countOf(v: number | Record<string, number> | undefined): string {
  if (v == null) return '—'
  if (typeof v === 'number') return fmtInt(v)
  const total = Object.values(v).reduce((a, b) => a + (typeof b === 'number' ? b : 0), 0)
  return fmtInt(total)
}

function PerColumn({ v }: { v: number | Record<string, number> | undefined }) {
  if (!v || typeof v === 'number') return null
  const entries = Object.entries(v).filter(([, x]) => x)
  if (!entries.length) return null
  return (
    <div className="flex flex-wrap gap-1">
      {entries.map(([k, x]) => (
        <Badge key={k} variant="outline" className="tabular">
          {k}: {x < 1 ? fmtPct(x, 2) : fmtInt(x)}
        </Badge>
      ))}
    </div>
  )
}

function Chips({ title, items }: { title: string; items?: string[] }) {
  return (
    <div className="flex flex-col gap-1">
      <span className="text-xs font-medium text-muted-foreground">{title}</span>
      <div className="flex flex-wrap gap-1">
        {items?.length ? items.map((c) => <Badge key={c} variant="outline">{c}</Badge>) : <span className="text-xs text-muted-foreground">—</span>}
      </div>
    </div>
  )
}

export function ValidationReport({ report }: { report: VR }) {
  return (
    <div className="flex flex-col gap-4">
      {report.ok ? (
        <Alert variant="success" title={`${t.data.format}: ${report.format}`} />
      ) : (
        <Alert variant="destructive" title={t.data.invalid}>
          <ul className="list-disc pl-4">
            {(report.errors ?? []).map((e) => (
              <li key={e}>{e}</li>
            ))}
          </ul>
        </Alert>
      )}
      {report.format !== 'builtin' && (
        <>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
            <Stat label={t.data.inferredFreq} value={report.inferred_freq ?? '—'} />
            <Stat label={t.data.nCells} value={fmtInt(report.n_series)} />
            <Stat label={t.data.rows} value={fmtInt(report.n_rows)} />
            <Stat label={t.data.period} value={fmtDate(report.start)} hint={fmtDate(report.end)} />
            <Stat label={t.data.duplicates} value={fmtInt(report.duplicates)} />
            <Stat label={t.data.gaps} value={fmtInt(report.gaps)} hint={report.gap_share != null ? fmtPct(report.gap_share, 2) : undefined} />
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="flex flex-col gap-1">
              <span className="text-xs font-medium text-muted-foreground">
                {t.data.nanShare}: {shareOf(report.nan_share)}
              </span>
              <PerColumn v={report.nan_share} />
            </div>
            <div className="flex flex-col gap-1">
              <span className="text-xs font-medium text-muted-foreground">
                {t.data.negatives}: {countOf(report.negative_values)}
              </span>
              <PerColumn v={report.negative_values} />
            </div>
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Chips title={t.data.knownFuture} items={report.covariates?.known_future} />
            <Chips title={t.data.forecastable} items={report.covariates?.forecastable} />
            <Chips title={t.data.pastOnly} items={report.covariates?.past_only} />
            <Chips title={t.data.static} items={report.covariates?.static} />
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Chips title={t.data.targetCandidates} items={report.target_candidates} />
            <div className="flex flex-col gap-1">
              <span className="text-xs font-medium text-muted-foreground">{t.data.columns}</span>
              <div className="flex flex-wrap gap-1">
                {(report.columns ?? []).map((c) => (
                  <Badge key={c.name} variant="muted">
                    {c.name} <span className="opacity-60">{c.dtype}</span>
                  </Badge>
                ))}
              </div>
            </div>
          </div>
        </>
      )}
      {!!report.notes?.length && (
        <Alert variant="info" title={t.data.notes}>
          <ul className="list-disc pl-4">
            {report.notes.map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
        </Alert>
      )}
    </div>
  )
}
