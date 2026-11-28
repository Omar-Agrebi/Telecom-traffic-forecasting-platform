import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { Trophy } from 'lucide-react'
import type { Experiment } from '@/api/types'
import { ModelName, StatusBadge } from '@/components/common'
import { Progress } from '@/components/ui/misc'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { fmt, label, t } from '@/i18n'
import { fmtSeconds, fmtTs } from '@/lib/format'
import { beatsCount, experimentLink } from '@/lib/experiments'

export function ExperimentTable({ rows, actions }: { rows: Experiment[]; actions?: (e: Experiment) => ReactNode }) {
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>{t.common.name}</TableHead>
          <TableHead>{t.common.status}</TableHead>
          <TableHead>
            <span className="inline-flex items-center gap-1">
              <Trophy className="size-3" /> {t.home.best}
            </span>
          </TableHead>
          <TableHead>{t.common.frequency}</TableHead>
          <TableHead>{t.common.created}</TableHead>
          <TableHead>{t.common.runtime}</TableHead>
          {actions && <TableHead />}
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((e) => {
          const nb = beatsCount(e)
          return (
            <TableRow key={e.id}>
              <TableCell className="max-w-72">
                <Link to={experimentLink(e)} className="block truncate font-medium hover:text-primary" title={e.name}>
                  {e.name}
                </Link>
                <span className="text-xs text-muted-foreground">
                  {e.id} · {e.dataset_id}
                  {e.summary?.n_cells != null && ` · ${e.summary.n_cells} ${t.common.cells}`}
                </span>
              </TableCell>
              <TableCell>
                <div className="flex w-32 flex-col gap-1">
                  <StatusBadge status={e.status} title={e.error} />
                  {(e.status === 'running' || e.status === 'queued') && <Progress value={e.percent} />}
                </div>
              </TableCell>
              <TableCell>
                {e.best_model ? (
                  <div className="flex flex-col gap-0.5">
                    <ModelName name={e.best_model} />
                    {nb != null && <span className="text-xs text-muted-foreground">{fmt(t.home.beatsBaseline, { n: nb })}</span>}
                  </div>
                ) : (
                  <span className="text-muted-foreground">—</span>
                )}
              </TableCell>
              <TableCell className="whitespace-nowrap">
                {label(t.freq, e.config.freq ?? 'h')} · H {e.config.horizon ?? '—'}
              </TableCell>
              <TableCell className="tabular whitespace-nowrap text-muted-foreground">{fmtTs(e.created)}</TableCell>
              <TableCell className="tabular whitespace-nowrap">{fmtSeconds(e.runtime_sec)}</TableCell>
              {actions && <TableCell className="text-right">{actions(e)}</TableCell>}
            </TableRow>
          )
        })}
      </TableBody>
    </Table>
  )
}
