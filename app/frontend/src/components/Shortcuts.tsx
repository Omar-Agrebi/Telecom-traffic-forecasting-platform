import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Dialog } from '@/components/ui/dialog'
import { openPalette } from '@/lib/palette'
import { t } from '@/i18n'

const GO: Record<string, string> = {
  h: '/',
  d: '/data',
  e: '/experiments',
  n: '/experiments/new',
  c: '/compare',
  f: '/forecast',
  m: '/methodology',
  p: '/capacity',
  a: '/anomalies',
  s: '/settings',
}

const isTyping = (el: EventTarget | null) => {
  const n = el as HTMLElement | null
  if (!n) return false
  return n.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(n.tagName)
}

export function Shortcuts() {
  const [open, setOpen] = useState(false)
  const nav = useNavigate()
  const pending = useRef<number | null>(null)

  useEffect(() => {
    const clear = () => {
      if (pending.current != null) window.clearTimeout(pending.current)
      pending.current = null
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey || isTyping(e.target)) return
      if (!open && document.querySelector('[role="dialog"]')) return
      if (e.key === '?') {
        e.preventDefault()
        setOpen((o) => !o)
        return
      }
      if (e.key === '/') {
        e.preventDefault()
        openPalette()
        return
      }
      if (pending.current != null) {
        const to = GO[e.key.toLowerCase()]
        clear()
        if (to) {
          e.preventDefault()
          nav(to)
        }
        return
      }
      if (e.key === 'g') pending.current = window.setTimeout(clear, 1200)
    }
    window.addEventListener('keydown', onKey)
    return () => {
      window.removeEventListener('keydown', onKey)
      clear()
    }
  }, [nav, open])

  const rows: [string[], string][] = [
    [['Ctrl / Cmd', 'K'], t.palette.sc.palette],
    [['/'], t.palette.sc.palette],
    [['?'], t.palette.sc.help],
    [['g', 'h'], t.nav.home],
    [['g', 'd'], t.nav.data],
    [['g', 'n'], t.nav.newExperiment],
    [['g', 'e'], t.nav.experiments],
    [['g', 'c'], t.nav.compare],
    [['g', 'f'], t.nav.forecast],
    [['g', 'm'], t.palette.methodology],
    [['g', 'p'], 'Capacity planning'],
    [['g', 'a'], 'Anomaly detection'],
    [['g', 's'], t.nav.settings],
    [['Esc'], t.palette.sc.close],
  ]
  return (
    <Dialog open={open} onOpenChange={setOpen} title={t.palette.sc.title} description={t.palette.sc.desc}>
      <dl className="grid grid-cols-[auto_1fr] items-center gap-x-6 gap-y-2 text-sm">
        {rows.map(([keys, label], i) => (
          <div key={i} className="contents">
            <dt className="flex items-center gap-1">
              {keys.map((k, j) => (
                <span key={j} className="flex items-center gap-1">
                  {j > 0 && <span className="text-xs text-muted-foreground">{t.palette.sc.then}</span>}
                  <kbd className="rounded border border-border bg-muted px-1.5 py-0.5 font-mono text-xs">{k}</kbd>
                </span>
              ))}
            </dt>
            <dd className="text-muted-foreground">{label}</dd>
          </div>
        ))}
      </dl>
    </Dialog>
  )
}
