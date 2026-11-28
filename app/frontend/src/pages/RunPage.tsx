import { useEffect, useRef } from 'react'
import { Link, useParams } from 'react-router-dom'
import { BarChart3, Radio, Square } from 'lucide-react'
import { useCancelExperiment, useExperiment } from '@/api/hooks'
import type { VariantProgress } from '@/api/types'
import { PageHeader } from '@/components/Layout'
import { ErrorState, Loading, PageSkeleton } from '@/components/States'
import { FamilyBadge, ModelName, StatusBadge } from '@/components/common'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { buttonVariants } from '@/components/ui/variants'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Alert, Progress, Stat } from '@/components/ui/misc'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { useProgress } from '@/hooks/useProgress'
import { fmt, t } from '@/i18n'
import { errorMessage } from '@/lib/errors'
import { fmtSeconds, fmtTs } from '@/lib/format'

function variantTone(s: VariantProgress['status']) {
  return s === 'failed' ? 'destructive' : s === 'done' ? 'success' : s === 'skipped' || s === 'cancelled' ? 'muted' : 'primary'
}

export default function RunPage() {
  const { id } = useParams()
  const exp = useExperiment(id, true)
  const { data: p, mode, error } = useProgress(id)
  const cancel = useCancelExperiment()
  const logRef = useRef<HTMLPreElement>(null)

  useEffect(() => {
    if (logRef.current) logRef.current.scrollTop = logRef.current.scrollHeight
  }, [p?.log_tail])

  if (exp.isLoading) return <PageSkeleton />
  if (exp.error) return <ErrorState error={exp.error} onRetry={() => exp.refetch()} />
  const e = exp.data!
  const status = p?.status ?? e.status
  const terminal = ['done', 'failed', 'cancelled'].includes(status)
  const order = p?.order?.length ? p.order : Object.keys(p?.variants ?? {})
  const pct = p?.percent ?? e.percent ?? 0
  const elapsed = p?.elapsed_sec ?? e.runtime_sec ?? 0
  // linear extrapolation; only meaningful once a few percent are done
  const etaSec = !terminal && status === 'running' && pct >= 3 && elapsed > 0 ? (elapsed * (100 - pct)) / pct : null
  const counts = order.reduce<Record<string, number>>((acc, n) => {
    const st = p?.variants[n]?.status ?? 'pending'
    acc[st] = (acc[st] ?? 0) + 1
    return acc
  }, {})

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title={e.name}
        description={`${t.run.title} · ${e.id} · ${e.dataset_id}`}
        actions={
          <>
            {!terminal && (
              <Button variant="destructive" disabled={cancel.isPending || p?.cancel_requested || e.cancel_requested} onClick={() => cancel.mutate(e.id)}>
                <Square /> {p?.cancel_requested || e.cancel_requested ? t.run.cancelling : t.run.cancel}
              </Button>
            )}
            {(status === 'done' || (terminal && status !== 'failed')) && (
              <Link to={`/experiments/${e.id}`} className={buttonVariants()}>
                <BarChart3 /> {t.run.viewResults}
              </Link>
            )}
            {status === 'failed' && (
              <Link to={`/experiments/${e.id}`} className={buttonVariants({ variant: 'outline' })}>
                <BarChart3 /> {t.run.viewResults}
              </Link>
            )}
          </>
        }
      />
      {cancel.error && <Alert variant="destructive" title={t.common.error}>{errorMessage(cancel.error)}</Alert>}
      {error && <ErrorState error={error} />}
      {status === 'queued' && <Alert variant="info" title={t.status.queued}>{t.run.queuedHint}</Alert>}
      {terminal && (
        <Alert variant={status === 'done' ? 'success' : status === 'failed' ? 'destructive' : 'warning'} title={fmt(t.run.finished, { status })}>
          {p?.error ?? e.error}
        </Alert>
      )}

      <div className="grid grid-cols-2 gap-2 md:grid-cols-5">
        <Stat label={t.common.status} value={<StatusBadge status={status} />} />
        <Stat label={t.run.elapsed} value={fmtSeconds(p?.elapsed_sec ?? e.runtime_sec)} hint={e.started ? fmtTs(e.started) : undefined} />
        <Stat label={t.ux.eta} value={terminal ? '—' : etaSec != null ? `~ ${fmtSeconds(etaSec)}` : t.ux.etaPending} hint={t.ux.etaHint} />
        <Stat label={t.run.overall} value={`${(p?.percent ?? e.percent ?? 0).toFixed(1)} %`} hint={`${p?.n_folds ?? '—'} ${t.run.folds}`} />
        <Stat
          label={t.common.models}
          value={order.length || e.config.models?.length || '—'}
          hint={
            <span className="inline-flex items-center gap-1">
              <Radio className="size-3" /> {mode === 'sse' ? t.run.live : t.run.polling}
            </span>
          }
        />
      </div>
      <Progress value={pct} tone={status === 'failed' ? 'destructive' : status === 'done' ? 'success' : 'primary'} className="h-2.5" />
      {order.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5" aria-label={t.run.perModel}>
          {order.map((name) => (
            <span key={name} className="inline-flex items-center gap-1 rounded-full border border-border bg-card py-0.5 pr-0.5 pl-2 text-xs">
              <ModelName name={name} />
              <StatusBadge status={p?.variants[name]?.status} />
            </span>
          ))}
          <span className="ml-1 text-xs text-muted-foreground">
            {Object.entries(counts)
              .map(([k, n]) => `${n} ${k}`)
              .join(' · ')}
          </span>
        </div>
      )}

      <Card>
        <CardHeader>
          <CardTitle>{t.run.perModel}</CardTitle>
          <CardDescription>{t.run.failedModels}</CardDescription>
        </CardHeader>
        <CardContent className="p-0">
          {!order.length ? (
            <Loading className="px-4" />
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>{t.common.model}</TableHead>
                  <TableHead>{t.common.status}</TableHead>
                  <TableHead className="w-[28%]">{t.run.folds}</TableHead>
                  <TableHead className="text-right">{t.run.fitTime}</TableHead>
                  <TableHead className="text-right">{t.run.predictTime}</TableHead>
                  <TableHead>{t.run.lastOrigin}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {order.map((name) => {
                  const v = p?.variants[name] ?? {}
                  const pct = v.n_folds ? (100 * (v.folds_done ?? 0)) / v.n_folds : 0
                  return (
                    <TableRow key={name} className={v.status === 'failed' ? 'bg-destructive-soft/40' : undefined}>
                      <TableCell>
                        <div className="flex flex-col gap-1">
                          <ModelName name={name} />
                          <span className="flex gap-1">
                            {v.family && <FamilyBadge family={v.family} />}
                            {v.train_window && <Badge variant="outline">{v.train_window}</Badge>}
                          </span>
                        </div>
                      </TableCell>
                      <TableCell>
                        <StatusBadge status={v.status} />
                        {v.error && <div className="mt-1 max-w-80 break-words text-xs text-destructive">{v.error}</div>}
                        {v.missing_note && <div className="mt-1 max-w-80 text-xs text-muted-foreground">{v.missing_note}</div>}
                      </TableCell>
                      <TableCell>
                        <div className="flex items-center gap-2">
                          <Progress value={v.status === 'done' ? 100 : pct} tone={variantTone(v.status)} />
                          <span className="tabular w-14 shrink-0 text-right text-xs text-muted-foreground">
                            {v.folds_done ?? 0}/{v.n_folds ?? p?.n_folds ?? '—'}
                          </span>
                        </div>
                      </TableCell>
                      <TableCell className="tabular text-right">{fmtSeconds(v.fit_time)}</TableCell>
                      <TableCell className="tabular text-right">{fmtSeconds(v.predict_time)}</TableCell>
                      <TableCell className="tabular whitespace-nowrap text-xs text-muted-foreground">{v.last_origin ? fmtTs(v.last_origin) : '—'}</TableCell>
                    </TableRow>
                  )
                })}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>{t.run.log}</CardTitle>
        </CardHeader>
        <CardContent>
          <pre ref={logRef} className="max-h-80 overflow-auto whitespace-pre-wrap rounded-md bg-muted p-3 font-mono text-xs leading-relaxed">
            {p?.log_tail?.length ? p.log_tail.join('\n') : (e.log ?? t.run.noLog)}
          </pre>
        </CardContent>
      </Card>
    </div>
  )
}
