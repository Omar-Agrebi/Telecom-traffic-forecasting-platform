import type { HTMLAttributes, ReactNode } from 'react'
import { cva, type VariantProps } from 'class-variance-authority'
import { AlertTriangle, CircleAlert, CircleCheck, Info } from 'lucide-react'
import { cn } from '@/lib/utils'

// ---------------------------------------------------------------- Progress

export function Progress({
  value,
  className,
  tone = 'primary',
}: {
  value: number
  className?: string
  tone?: 'primary' | 'success' | 'destructive' | 'muted'
}) {
  const v = Math.max(0, Math.min(100, value || 0))
  const bar = { primary: 'bg-primary', success: 'bg-success', destructive: 'bg-destructive', muted: 'bg-muted-foreground/40' }[tone]
  return (
    <div role="progressbar" aria-valuenow={v} aria-valuemin={0} aria-valuemax={100} className={cn('h-2 w-full overflow-hidden rounded-full bg-muted', className)}>
      <div className={cn('h-full rounded-full transition-all duration-500', bar)} style={{ width: `${v}%` }} />
    </div>
  )
}

// ---------------------------------------------------------------- Tooltip (CSS only: hover and keyboard focus)

export function Tooltip({
  content,
  children,
  className,
  side = 'top',
}: {
  content: ReactNode
  children: ReactNode
  className?: string
  side?: 'top' | 'bottom'
}) {
  if (!content) return <>{children}</>
  return (
    <span className={cn('group/tt relative inline-flex', className)} tabIndex={0}>
      {children}
      <span
        role="tooltip"
        className={cn(
          'pointer-events-none absolute left-1/2 z-[1500] hidden w-max max-w-[min(18rem,calc(100vw-2rem))] -translate-x-1/2 whitespace-normal rounded-md bg-foreground px-2 py-1 text-xs font-normal normal-case tracking-normal text-background shadow-md group-hover/tt:block group-focus/tt:block',
          side === 'top' ? 'bottom-full mb-1.5' : 'top-full mt-1.5',
        )}
      >
        {content}
      </span>
    </span>
  )
}

// ---------------------------------------------------------------- Skeleton

export function Skeleton({ className }: { className?: string }) {
  return <div className={cn('animate-pulse rounded-md bg-muted', className)} />
}

// ---------------------------------------------------------------- Alert

const alertVariants = cva('flex gap-3 rounded-lg border p-3 text-sm [&>svg]:mt-0.5 [&>svg]:size-4 [&>svg]:shrink-0', {
  variants: {
    variant: {
      info: 'border-info/30 bg-info-soft [&>svg]:text-info',
      warning: 'border-warning/30 bg-warning-soft [&>svg]:text-warning',
      destructive: 'border-destructive/30 bg-destructive-soft [&>svg]:text-destructive',
      success: 'border-success/30 bg-success-soft [&>svg]:text-success',
    },
  },
  defaultVariants: { variant: 'info' },
})

const alertIcons = { info: Info, warning: AlertTriangle, destructive: CircleAlert, success: CircleCheck }

export function Alert({
  variant = 'info',
  title,
  children,
  className,
  ...p
}: Omit<HTMLAttributes<HTMLDivElement>, 'title'> & VariantProps<typeof alertVariants> & { title?: ReactNode }) {
  const Icon = alertIcons[variant ?? 'info']
  return (
    <div role="alert" className={cn(alertVariants({ variant }), className)} {...p}>
      <Icon />
      <div className="flex min-w-0 flex-col gap-1">
        {title && <div className="font-medium">{title}</div>}
        {children && <div className="break-words text-muted-foreground">{children}</div>}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------- Stat tile

export function Stat({ label, value, hint, className }: { label: ReactNode; value: ReactNode; hint?: ReactNode; className?: string }) {
  return (
    <div className={cn('flex min-w-0 flex-col gap-0.5 rounded-lg border border-border bg-card p-3', className)}>
      <span className="text-xs font-medium text-muted-foreground">{label}</span>
      <span className="tabular truncate text-lg font-semibold">{value}</span>
      {hint && <span className="truncate text-xs text-muted-foreground">{hint}</span>}
    </div>
  )
}
