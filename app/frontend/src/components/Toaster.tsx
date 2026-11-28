import { useEffect, useState } from 'react'
import { CircleAlert, CircleCheck, Info, X } from 'lucide-react'
import { dismissToast, subscribeToasts, type ToastItem } from '@/lib/toast'
import { t } from '@/i18n'
import { cn } from '@/lib/utils'

const ICON = { success: CircleCheck, error: CircleAlert, info: Info }
const TONE = {
  success: 'border-success/40 text-success',
  error: 'border-destructive/40 text-destructive',
  info: 'border-info/40 text-info',
}

/** Global toast host: mount once (Layout). Use `toast.success(...)` / `toast.error(...)` from lib/toast. */
export function Toaster() {
  const [items, setItems] = useState<ToastItem[]>([])
  useEffect(() => subscribeToasts(setItems), [])
  return (
    <div className="pointer-events-none fixed right-4 bottom-4 z-[3000] flex w-80 max-w-[calc(100vw-2rem)] flex-col gap-2" role="region" aria-label={t.ux.notifications}>
      {items.map((i) => {
        const Icon = ICON[i.kind]
        return (
          <div
            key={i.id}
            role={i.kind === 'error' ? 'alert' : 'status'}
            className={cn('pointer-events-auto flex items-start gap-2 rounded-lg border bg-card p-3 text-sm text-foreground shadow-lg', TONE[i.kind])}
          >
            <Icon className="mt-0.5 size-4 shrink-0" />
            <span className="min-w-0 flex-1 break-words text-foreground">{i.message}</span>
            <button type="button" aria-label={t.ux.dismiss} onClick={() => dismissToast(i.id)} className="cursor-pointer rounded p-0.5 text-muted-foreground hover:bg-accent">
              <X className="size-3.5" />
            </button>
          </div>
        )
      })}
    </div>
  )
}
