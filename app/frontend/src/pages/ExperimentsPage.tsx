import { useState } from 'react'
import { Link } from 'react-router-dom'
import { FlaskConical, Trash2 } from 'lucide-react'
import { useDeleteExperiment, useExperiments } from '@/api/hooks'
import type { Experiment } from '@/api/types'
import { PageHeader } from '@/components/Layout'
import { Empty, ErrorState, RowsSkeleton } from '@/components/States'
import { ExperimentTable } from '@/components/ExperimentTable'
import { Button } from '@/components/ui/button'
import { buttonVariants } from '@/components/ui/variants'
import { Card } from '@/components/ui/card'
import { Dialog } from '@/components/ui/dialog'
import { Alert } from '@/components/ui/misc'
import { fmt, t } from '@/i18n'
import { errorMessage } from '@/lib/errors'
import { toast } from '@/lib/toast'

export default function ExperimentsPage() {
  const ex = useExperiments({ poll: true })
  const del = useDeleteExperiment()
  const [target, setTarget] = useState<Experiment | null>(null)

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title={t.nav.experiments}
        actions={
          <Link to="/experiments/new" className={buttonVariants()}>
            <FlaskConical /> {t.home.newExperiment}
          </Link>
        }
      />
      {del.error && <Alert variant="destructive" title={t.common.error}>{errorMessage(del.error)}</Alert>}
      <Card>
        {ex.isLoading ? (
          <div className="p-4"><RowsSkeleton rows={6} /></div>
        ) : ex.error ? (
          <ErrorState error={ex.error} onRetry={() => ex.refetch()} className="m-4" />
        ) : !ex.data?.length ? (
          <Empty
            className="m-4"
            icon={<FlaskConical className="size-6 opacity-60" />}
            action={
              <Link to="/experiments/new" className={buttonVariants({ size: 'sm' })}>
                <FlaskConical /> {t.ux.createFirst}
              </Link>
            }
          >
            {t.home.noExperiments}
          </Empty>
        ) : (
          <ExperimentTable
            rows={ex.data}
            actions={(e) => (
              <Button
                size="icon"
                variant="ghost"
                aria-label={t.common.delete}
                title={t.common.delete}
                disabled={e.status === 'queued' || e.status === 'running'}
                onClick={() => setTarget(e)}
              >
                <Trash2 />
              </Button>
            )}
          />
        )}
      </Card>
      <Dialog
        open={!!target}
        onOpenChange={(o) => !o && setTarget(null)}
        title={t.common.delete}
        description={target ? fmt(t.common.confirmDelete, { name: target.name }) : ''}
        footer={
          <>
            <Button variant="outline" onClick={() => setTarget(null)}>
              {t.common.cancel}
            </Button>
            <Button
              variant="destructive"
              disabled={del.isPending}
              onClick={() =>
                target &&
                del.mutate(target.id, {
                  onSuccess: () => toast.success(fmt(t.ux.deleted, { name: target.name })),
                  onSettled: () => setTarget(null),
                })
              }
            >
              {t.common.delete}
            </Button>
          </>
        }
      />
    </div>
  )
}
