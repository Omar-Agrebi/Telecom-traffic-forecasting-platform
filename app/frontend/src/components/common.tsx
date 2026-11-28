import { CheckCircle2, CircleDashed, CircleSlash, Loader2, XCircle, Clock } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Tooltip } from '@/components/ui/misc'
import { t, label } from '@/i18n'
import type { ModelInfo } from '@/api/types'

const STATUS_VARIANT: Record<string, 'success' | 'info' | 'destructive' | 'muted' | 'warning'> = {
  done: 'success',
  ready: 'success',
  running: 'info',
  queued: 'muted',
  pending: 'muted',
  failed: 'destructive',
  invalid: 'destructive',
  cancelled: 'warning',
  skipped: 'warning',
}

const STATUS_ICON: Record<string, typeof CheckCircle2> = {
  done: CheckCircle2,
  ready: CheckCircle2,
  running: Loader2,
  queued: Clock,
  pending: CircleDashed,
  failed: XCircle,
  invalid: XCircle,
  cancelled: CircleSlash,
  skipped: CircleSlash,
}

export function StatusBadge({ status, title }: { status: string | undefined; title?: string | null }) {
  const s = status ?? 'pending'
  const Icon = STATUS_ICON[s] ?? CircleDashed
  const b = (
    <Badge variant={STATUS_VARIANT[s] ?? 'muted'}>
      <Icon className={s === 'running' ? 'animate-spin' : undefined} />
      {label(t.status as Record<string, string>, s)}
    </Badge>
  )
  return title ? <Tooltip content={title}>{b}</Tooltip> : b
}

/** Model variant name: "lightgbm+cov" -> "lightgbm" + a "+cov" chip. */
export function ModelName({ name, labels }: { name: string; labels?: Record<string, string> }) {
  const cov = name.endsWith('+cov')
  const base = cov ? name.slice(0, -4) : name
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className="font-medium">{labels?.[base] ?? base}</span>
      {cov && <Badge variant="info">{t.results.covariates}</Badge>}
    </span>
  )
}

export function CapabilityChips({ m }: { m: ModelInfo }) {
  return (
    <span className="flex flex-wrap gap-1">
      {m.supports_exog && <Badge variant="outline">{t.wizard.capCov}</Badge>}
      {m.supports_quantiles && (
        <Tooltip content={m.quantile_source}>
          <Badge variant="outline">{t.wizard.capQuant}</Badge>
        </Tooltip>
      )}
      {m.is_global && <Badge variant="outline">{t.wizard.capGlobal}</Badge>}
      {m.optional && <Badge variant="muted">{t.wizard.optional}</Badge>}
    </span>
  )
}

export function FamilyBadge({ family }: { family: string }) {
  return <Badge variant={family === 'baseline' ? 'muted' : 'soft'}>{label(t.family, family)}</Badge>
}
