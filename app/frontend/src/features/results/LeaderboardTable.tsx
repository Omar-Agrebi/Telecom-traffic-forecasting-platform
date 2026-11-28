import { useMemo, useState } from 'react'
import { Award } from 'lucide-react'
import type { LeaderboardRow } from '@/api/types'
import { FamilyBadge, ModelName, StatusBadge } from '@/components/common'
import { Badge } from '@/components/ui/badge'
import { Tooltip } from '@/components/ui/misc'
import { SortableHead, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { t } from '@/i18n'
import { fmtSeconds } from '@/lib/format'
import { fmtMetric } from '@/lib/metrics'
import { cn, sortRows, type SortDir } from '@/lib/utils'
import { modelColor } from './palette'

const COLS = ['mase', 'mase_median', 'mean_rank', 'skill', 'mae', 'rmse', 'wape', 'smape', 'pinball', 'coverage', 'dm_pvalue'] as const

type Key = (typeof COLS)[number] | 'rank' | 'model' | 'family' | 'fit_time' | 'predict_time'

export function LeaderboardTable({ rows, metric, compact = false, labels }: { rows: LeaderboardRow[]; metric: string; compact?: boolean; labels?: Record<string, string> }) {
  const [sort, setSort] = useState<{ k: Key; d: SortDir } | null>(null)
  const sorted = useMemo(() => {
    if (!sort) return rows
    return sortRows(rows, (r) => (sort.k === 'fit_time' ? r.fit_time : (r as unknown as Record<string, unknown>)[sort.k]), sort.d)
  }, [rows, sort])
  const cols: readonly (typeof COLS)[number][] = compact
    ? Array.from(new Set([metric, 'mase', 'skill', 'mae', 'wape', 'coverage'].filter((c): c is (typeof COLS)[number] => (COLS as readonly string[]).includes(c))))
    : COLS
  const head = (k: Key, l: string, cls = 'text-right') => (
    <SortableHead
      key={k}
      label={l}
      className={cn(cls, k === metric && 'bg-primary-soft/60')}
      title={t.metricHelp[k]}
      active={sort?.k === k}
      dir={sort?.d ?? 'asc'}
      onSort={() => setSort((s) => ({ k, d: s?.k === k && s.d === 'asc' ? 'desc' : 'asc' }))}
    />
  )
  return (
    <Table>
      <TableHeader>
        <TableRow>
          {head('rank', t.results.rank, 'w-10')}
          {head('model', t.common.model, 'text-left')}
          {!compact && head('family', t.results.family, 'text-left')}
          {cols.map((c) => head(c, t.metrics[c] ?? c))}
          {!compact && head('fit_time', t.metrics.fit_time)}
          {!compact && head('predict_time', t.metrics.predict_time)}
          {!compact && <TableHead>{t.results.trainWindow}</TableHead>}
        </TableRow>
      </TableHeader>
      <TableBody>
        {sorted.map((r) => {
          const ok = r.status === 'done'
          return (
            <TableRow key={r.model} className={cn(r.is_baseline && 'bg-muted/70', !ok && 'text-muted-foreground')}>
              <TableCell className="tabular font-medium">{ok ? r.rank : '—'}</TableCell>
              <TableCell className="min-w-44">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span aria-hidden className="size-2.5 shrink-0 rounded-full" style={{ background: modelColor(r.model, r.family) }} />
                  <ModelName name={r.model} labels={labels} />
                  {r.is_baseline && <Badge variant="muted">{t.results.baseline}</Badge>}
                  {r.beats_baseline && !r.is_baseline && (
                    <Badge variant="success">
                      <Award /> {t.results.beats}
                    </Badge>
                  )}
                </div>
                {!ok && r.error && (
                  <div className="mt-1 max-w-96 break-words text-xs text-destructive">
                    {t.results.failedReason}: {r.error}
                  </div>
                )}
              </TableCell>
              {!compact && (
                <TableCell>
                  <div className="flex flex-col items-start gap-1">
                    <FamilyBadge family={r.family} />
                    {!ok && <StatusBadge status={r.status} />}
                  </div>
                </TableCell>
              )}
              {cols.map((c) => (
                <TableCell key={c} className={cn('tabular whitespace-nowrap text-right', c === metric && 'bg-primary-soft/30 font-semibold')}>
                  {c === 'dm_pvalue' && r.dm_pvalue != null ? (
                    <Tooltip content={`DM stat ${fmtMetric('dm', r.dm_stat)}`}>
                      <span className={cn(r.dm_pvalue < 0.05 && 'text-success')}>{fmtMetric(c, r.dm_pvalue)}</span>
                    </Tooltip>
                  ) : (
                    fmtMetric(c, (r as unknown as Record<string, unknown>)[c])
                  )}
                </TableCell>
              ))}
              {!compact && <TableCell className="tabular text-right">{fmtSeconds(r.fit_time)}</TableCell>}
              {!compact && <TableCell className="tabular text-right">{fmtSeconds(r.predict_time)}</TableCell>}
              {!compact && (
                <TableCell className="whitespace-nowrap text-xs text-muted-foreground">
                  {r.train_window ?? '—'}
                  {r.n_fits != null && ` · ${r.n_fits} ${t.results.nFits.toLowerCase()}`}
                </TableCell>
              )}
            </TableRow>
          )
        })}
      </TableBody>
    </Table>
  )
}

