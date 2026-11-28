import { Link } from 'react-router-dom'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { fmt, t } from '@/i18n'
import { colorFor } from '@/lib/chart'
import { fmtSeconds } from '@/lib/format'
import { fmtMetric } from '@/lib/metrics'
import { cn } from '@/lib/utils'
import { compareModels, goodness, rowsOf, val, type CompareItem } from './compare'
import { computeKpis } from './insights'
import { ResultTile } from './KpiStrip'
import { modelColor } from './palette'

export function CompareSummary({ items }: { items: CompareItem[] }) {
  return (
    <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
      {items.map((x, i) => {
        const k = computeKpis(x.lb.rows, x.e.runtime_sec)
        return (
          <div key={x.e.id} className="flex flex-col gap-1.5 rounded-lg border border-border bg-card p-2" style={{ borderTopColor: colorFor(i), borderTopWidth: 3 }}>
            <Link to={`/experiments/${x.e.id}`} className="truncate px-1 text-sm font-semibold hover:text-primary" title={x.e.name}>
              {x.e.name}
            </Link>
            <div className="grid grid-cols-2 gap-1.5">
              <ResultTile label={t.resultsX.compare.bestModel} value={k.best?.model ?? '—'} swatch={k.best ? modelColor(k.best.model, k.best.family) : undefined} hint={`MASE ${fmtMetric('mase', k.best?.mase)}`} title={k.best?.model} />
              <ResultTile label={t.resultsX.kpi.skill} value={fmtMetric('skill', k.best?.skill)} tone={(k.best?.skill ?? 0) > 0 ? 'good' : 'bad'} hint={`${k.nBeat} / ${k.nModels} ${t.resultsX.compare.beat}`} />
              <ResultTile label={t.resultsX.kpi.coverage} value={fmtMetric('coverage', k.best?.coverage)} />
              <ResultTile label={t.resultsX.kpi.runtime} value={fmtSeconds(k.totalRuntime)} />
            </div>
          </div>
        )
      })}
    </div>
  )
}

export function DeltaTable({ items, metric, refIdx }: { items: CompareItem[]; metric: string; refIdx: number }) {
  const maps = items.map((x) => rowsOf(x.lb))
  const models = compareModels(items, metric, refIdx)
  const bestPerExp = maps.map((m) => {
    let best: string | null = null
    let g = -Infinity
    for (const [name, r] of m) {
      const v = val(r, metric)
      if (v != null && !r.is_baseline && goodness(metric, v) > g) {
        g = goodness(metric, v)
        best = name
      }
    }
    return best
  })
  const wins = items.map(() => 0)
  let contested = 0
  for (const m of models) {
    const vs = maps.map((mp) => val(mp.get(m), metric))
    const ok = vs.map((v, i) => [v, i] as const).filter((x): x is readonly [number, number] => x[0] != null)
    if (ok.length < 2) continue
    contested++
    const top = Math.max(...ok.map(([v]) => goodness(metric, v)))
    ok.forEach(([v, i]) => {
      if (goodness(metric, v) === top) wins[i]++
    })
  }
  const pctDelta = metric === 'mase' || metric === 'mae' || metric === 'rmse' || metric === 'pinball' || metric === 'mase_median'
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>{t.common.model}</TableHead>
          {items.map((x, i) => (
            <TableHead key={x.e.id} className="text-right normal-case">
              <span className="inline-flex items-center gap-1.5">
                <span aria-hidden className="size-2.5 rounded-sm" style={{ background: colorFor(i) }} />
                <span className="max-w-48 truncate" title={x.e.name}>
                  {x.e.name}
                </span>
                {i === refIdx && <span className="rounded bg-muted px-1 text-[10px] font-semibold uppercase">{t.resultsX.compare.ref}</span>}
              </span>
              <div className="text-[11px] font-normal text-muted-foreground">{fmt(t.resultsX.compare.wins, { n: wins[i], total: contested })}</div>
            </TableHead>
          ))}
        </TableRow>
      </TableHeader>
      <TableBody>
        {models.map((m) => {
          const vs = maps.map((mp) => val(mp.get(m), metric))
          const present = vs.filter((v): v is number => v != null)
          const top = present.length > 1 ? Math.max(...present.map((v) => goodness(metric, v))) : null
          const ref = vs[refIdx]
          const isBase = maps.some((mp) => mp.get(m)?.is_baseline)
          return (
            <TableRow key={m} className={cn(isBase && 'bg-muted/60')}>
              <TableCell>
                <span className="inline-flex items-center gap-1.5 font-medium">
                  <span aria-hidden className="size-2.5 rounded-full" style={{ background: modelColor(m) }} />
                  {m}
                  {isBase && <span className="text-xs font-normal text-muted-foreground">({t.results.baseline})</span>}
                </span>
              </TableCell>
              {vs.map((v, i) => {
                const delta = v != null && ref != null && i !== refIdx ? v - ref : null
                const better = delta != null && v != null && ref != null ? goodness(metric, v) - goodness(metric, ref) : 0
                return (
                  <TableCell key={i} className="tabular whitespace-nowrap text-right">
                    {v == null ? (
                      <span className="text-muted-foreground">—</span>
                    ) : (
                      <span className={cn(top != null && goodness(metric, v) === top && 'font-semibold text-primary')}>
                        {bestPerExp[i] === m && <span title={t.resultsX.compare.bestModel}>★ </span>}
                        {fmtMetric(metric, v)}
                      </span>
                    )}
                    {delta != null && (
                      <span className={cn('ml-2 text-xs', better > 1e-12 ? 'text-success' : better < -1e-12 ? 'text-destructive' : 'text-muted-foreground')}>
                        {delta > 0 ? '+' : delta < 0 ? '−' : '±'}
                        {pctDelta && ref ? `${Math.abs((delta / ref) * 100).toFixed(1)} %` : fmtMetric(metric, Math.abs(delta))}
                      </span>
                    )}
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

