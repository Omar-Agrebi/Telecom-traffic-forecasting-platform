import type { ReactNode } from 'react'
import { Inbox, Loader2, RefreshCw } from 'lucide-react'
import { Alert, Skeleton } from '@/components/ui/misc'
import { Button } from '@/components/ui/button'
import { isApiError } from '@/api/client'
import { errorMessage } from '@/lib/errors'
import { t, fmt } from '@/i18n'
import { cn } from '@/lib/utils'

export function Loading({ label = t.common.loading, className }: { label?: string; className?: string }) {
  return (
    <div className={cn('flex items-center gap-2 py-6 text-sm text-muted-foreground', className)}>
      <Loader2 className="size-4 animate-spin text-primary" />
      {label}
    </div>
  )
}

export function ChartSkeleton({ height = 280 }: { height?: number }) {
  return (
    <div style={{ height }} className="w-full">
      <Skeleton className="h-full w-full" />
    </div>
  )
}

/** Generic page-shaped skeleton (header, KPI row, two panels) for route fallbacks and first loads. */
export function PageSkeleton() {
  return (
    <div className="flex flex-col gap-4" aria-busy="true" aria-label={t.common.loading}>
      <Skeleton className="h-7 w-64" />
      <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
        {[0, 1, 2, 3].map((i) => (
          <Skeleton key={i} className="h-20" />
        ))}
      </div>
      <div className="grid gap-4 xl:grid-cols-2">
        <Skeleton className="h-72" />
        <Skeleton className="h-72" />
      </div>
    </div>
  )
}

/** Skeleton rows for a card that lists key/value or table content. */
export function RowsSkeleton({ rows = 5 }: { rows?: number }) {
  return (
    <div className="flex flex-col gap-2" aria-busy="true" aria-label={t.common.loading}>
      {Array.from({ length: rows }, (_, i) => (
        <Skeleton key={i} className="h-5 w-full" />
      ))}
    </div>
  )
}

export function ErrorState({ error, onRetry, title = t.common.error, className }: { error: unknown; onRetry?: () => void; title?: string; className?: string }) {
  const missing = isApiError(error) && error.status === 404 && /^Not Found$/i.test(error.detail)
  return (
    <Alert variant="destructive" title={title} className={className}>
      <span>{missing ? fmt(t.common.endpointMissing, { path: errorMessage(error) }) : errorMessage(error)}</span>
      {onRetry && (
        <Button size="sm" variant="outline" className="mt-2 w-fit" onClick={onRetry}>
          <RefreshCw /> {t.common.retry}
        </Button>
      )}
    </Alert>
  )
}

export function Empty({ children = t.common.empty, icon, className, action }: { children?: ReactNode; icon?: ReactNode; className?: string; action?: ReactNode }) {
  return (
    <div className={cn('flex flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-border px-4 py-8 text-center text-sm text-muted-foreground', className)}>
      {icon ?? <Inbox className="size-6 opacity-60" />}
      <div>{children}</div>
      {action}
    </div>
  )
}

/** Renders loading / error / content for a react-query result. */
export function QueryState<T>({
  q,
  children,
  skeleton,
}: {
  q: { data: T | undefined; isLoading: boolean; error: unknown; refetch: () => unknown }
  children: (data: T) => ReactNode
  skeleton?: ReactNode
}) {
  if (q.isLoading) return <>{skeleton ?? <Loading />}</>
  if (q.error && q.data === undefined) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  if (q.data === undefined) return null
  return <>{children(q.data)}</>
}
