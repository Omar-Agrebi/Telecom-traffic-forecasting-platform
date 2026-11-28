import { useCallback, useEffect, useMemo, useRef, useState, type ComponentType, type KeyboardEvent as ReactKeyboardEvent } from 'react'
import { createPortal } from 'react-dom'
import { useNavigate } from 'react-router-dom'
import { Activity, Gauge, Radar, BarChart3, BookOpen, Command, CornerDownLeft, Database, FlaskConical, GitCompare, Home, Moon, Play, Radio, Search, Settings } from 'lucide-react'
import { useCells, useExperiments, useForecastJobs } from '@/api/hooks'
import { useTheme } from '@/hooks/useTheme'
import { t, fmt } from '@/i18n'
import { fuzzyBest } from '@/lib/fuzzy'
import { PALETTE_EVENT } from '@/lib/palette'
import { cn } from '@/lib/utils'

interface Item {
  id: string
  group: 'page' | 'action' | 'cell' | 'experiment' | 'forecast'
  title: string
  hint?: string
  keywords?: string[]
  icon: ComponentType<{ className?: string }>
  run: () => void
}

const RECENT_KEY = 'palette-recent'
const loadRecent = (): string[] => {
  try {
    return JSON.parse(localStorage.getItem(RECENT_KEY) ?? '[]') as string[]
  } catch {
    return []
  }
}
const saveRecent = (ids: string[]) => {
  try {
    localStorage.setItem(RECENT_KEY, JSON.stringify(ids.slice(0, 5)))
  } catch {
    /* storage unavailable */
  }
}

export function CommandPalette() {
  const [open, setOpen] = useState(false)

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setOpen((o) => !o)
      }
    }
    const onOpen = () => setOpen(true)
    window.addEventListener('keydown', onKey)
    window.addEventListener(PALETTE_EVENT, onOpen)
    return () => {
      window.removeEventListener('keydown', onKey)
      window.removeEventListener(PALETTE_EVENT, onOpen)
    }
  }, [])

  return open ? <PaletteBody close={() => setOpen(false)} /> : null
}

function PaletteBody({ close }: { close: () => void }) {
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  const [recent] = useState<string[]>(loadRecent)
  const nav = useNavigate()
  const { toggle } = useTheme()
  const listRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    inputRef.current?.focus()
  }, [])

  // Mounted only while the palette is open, so these queries load lazily.
  const cellsQ = useCells('builtin')
  const exps = useExperiments()
  const fcs = useForecastJobs()

  const go = useCallback((to: string) => () => nav(to), [nav])

  const items: Item[] = useMemo(() => {
    const list: Item[] = [
      { id: 'p:/', group: 'page', title: t.nav.home, icon: Home, run: go('/'), keywords: ['dashboard'] },
      { id: 'p:/data', group: 'page', title: t.nav.data, icon: Database, run: go('/data'), keywords: ['dataset', 'cells'] },
      { id: 'p:/experiments/new', group: 'page', title: t.nav.newExperiment, icon: FlaskConical, run: go('/experiments/new'), keywords: ['benchmark', 'wizard'] },
      { id: 'p:/experiments', group: 'page', title: t.nav.experiments, icon: BarChart3, run: go('/experiments'), keywords: ['results', 'leaderboard'] },
      { id: 'p:/compare', group: 'page', title: t.nav.compare, icon: GitCompare, run: go('/compare') },
      { id: 'p:/forecast', group: 'page', title: t.nav.forecast, icon: Activity, run: go('/forecast'), keywords: ['alerts'] },
      ...EXTRA_PAGES.map((p) => ({ id: `p:${p.to}`, group: 'page' as const, title: p.title, icon: p.icon, run: go(p.to), keywords: p.keywords })),
      { id: 'p:/methodology', group: 'page', title: t.palette.methodology, icon: BookOpen, run: go('/methodology'), keywords: ['glossary', 'metrics', 'about', 'jury'] },
      { id: 'p:/settings', group: 'page', title: t.nav.settings, icon: Settings, run: go('/settings') },
      { id: 'a:new', group: 'action', title: t.nav.newExperiment, hint: t.palette.actionNew, icon: FlaskConical, run: go('/experiments/new') },
      { id: 'a:demo', group: 'action', title: t.palette.runDemo, hint: t.palette.runDemoHint, icon: Play, keywords: ['quick', 'demo'], run: go('/experiments/new?dataset=builtin&preset=quick') },
      { id: 'a:theme', group: 'action', title: t.palette.toggleTheme, icon: Moon, keywords: ['dark', 'light'], run: toggle },
    ]
    for (const c of cellsQ.data?.cells ?? []) {
      list.push({
        id: `c:${c.cell_id}`,
        group: 'cell',
        title: c.cell_id,
        hint: [c.area_type, c.band != null ? `B${c.band}` : null].filter(Boolean).join(' · '),
        icon: Radio,
        run: go(`/data/builtin/cell/${encodeURIComponent(c.cell_id)}`),
      })
    }
    for (const e of exps.data ?? []) {
      list.push({
        id: `e:${e.id}`,
        group: 'experiment',
        title: e.name || e.id,
        hint: `${e.status}${e.best_model ? ' · ' + e.best_model : ''}`,
        keywords: [e.id],
        icon: BarChart3,
        run: go(e.status === 'queued' || e.status === 'running' ? `/experiments/${e.id}/run` : `/experiments/${e.id}`),
      })
    }
    for (const f of fcs.data ?? []) {
      list.push({ id: `f:${f.id}`, group: 'forecast', title: `${t.nav.forecast} ${f.id}`, hint: `${f.model ?? ''} · ${f.status}`, keywords: [f.id, f.model ?? ''], icon: Activity, run: go(`/forecast/${f.id}`) })
    }
    return list
  }, [cellsQ.data, exps.data, fcs.data, go, toggle])

  const results = useMemo(() => {
    if (!query.trim()) {
      const rec = recent.map((id) => items.find((i) => i.id === id)).filter((i): i is Item => !!i)
      const recIds = new Set(rec.map((i) => i.id))
      const base = items.filter((i) => (i.group === 'page' || i.group === 'action') && !recIds.has(i.id))
      return [...rec.map((i) => ({ item: i, recent: true })), ...base.map((i) => ({ item: i, recent: false }))]
    }
    return items
      .map((item) => ({ item, score: fuzzyBest(query, [item.title, ...(item.keywords ?? []), item.hint ?? '']) }))
      .filter((r): r is { item: Item; score: number } => r.score != null)
      .sort((a, b) => b.score - a.score)
      .slice(0, 40)
      .map((r) => ({ item: r.item, recent: false }))
  }, [query, items, recent])

  useEffect(() => {
    listRef.current?.querySelector(`[data-idx="${active}"]`)?.scrollIntoView({ block: 'nearest' })
  }, [active])

  const choose = (item: Item) => {
    saveRecent([item.id, ...recent.filter((r) => r !== item.id)])
    close()
    item.run()
  }

  const onKeyDown = (e: ReactKeyboardEvent) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      setActive((a) => Math.min(a + 1, results.length - 1))
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      setActive((a) => Math.max(a - 1, 0))
    } else if (e.key === 'Enter') {
      e.preventDefault()
      const r = results[active]
      if (r) choose(r.item)
    } else if (e.key === 'Escape') {
      e.preventDefault()
      close()
    }
  }

  const activeId = results[active] ? `pal-opt-${active}` : undefined
  const labelOf = (r: { item: Item; recent: boolean }) => (r.recent ? t.palette.recent : t.palette.groups[r.item.group])
  return createPortal(
    <div className="fixed inset-0 z-[3000] flex items-start justify-center p-4 pt-[12vh]">
      <div className="absolute inset-0 bg-black/40" onClick={close} />
      <div role="dialog" aria-modal="true" aria-label={t.palette.title} className="relative z-10 flex max-h-[70vh] w-full max-w-xl flex-col overflow-hidden rounded-lg border border-border bg-card shadow-xl">
        <div className="flex items-center gap-2 border-b border-border px-3">
          <Search className="size-4 text-muted-foreground" aria-hidden />
          <input
            ref={inputRef}
            role="combobox"
            aria-expanded="true"
            aria-controls="pal-list"
            aria-activedescendant={activeId}
            aria-autocomplete="list"
            aria-label={t.palette.title}
            value={query}
            onChange={(e) => {
              setQuery(e.target.value)
              setActive(0)
            }}
            onKeyDown={onKeyDown}
            placeholder={t.palette.placeholder}
            className="h-12 flex-1 bg-transparent text-sm outline-none placeholder:text-muted-foreground"
          />
          <kbd className="rounded border border-border px-1.5 py-0.5 text-[10px] text-muted-foreground">Esc</kbd>
        </div>
        <div id="pal-list" role="listbox" ref={listRef} className="overflow-y-auto p-1.5">
          {results.length === 0 && <p className="p-6 text-center text-sm text-muted-foreground">{fmt(t.palette.none, { q: query })}</p>}
          {results.map((r, i) => {
            const label = labelOf(r)
            const prevLabel = i > 0 ? labelOf(results[i - 1]) : null
            const Icon = r.item.icon
            return (
              <div key={r.item.id + (r.recent ? ':r' : '')}>
                {label !== prevLabel && <div className="px-2 pt-2 pb-1 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">{label}</div>}
                <div
                  id={`pal-opt-${i}`}
                  data-idx={i}
                  role="option"
                  aria-selected={i === active}
                  onMouseMove={() => setActive(i)}
                  onClick={() => choose(r.item)}
                  className={cn('flex cursor-pointer items-center gap-2.5 rounded-md px-2.5 py-2 text-sm', i === active ? 'bg-primary-soft text-primary' : 'text-foreground')}
                >
                  <Icon className="size-4 shrink-0" aria-hidden />
                  <span className="truncate">{r.item.title}</span>
                  {r.item.hint && <span className="ml-auto truncate pl-3 text-xs text-muted-foreground">{r.item.hint}</span>}
                </div>
              </div>
            )
          })}
        </div>
        <div className="flex items-center gap-3 border-t border-border px-3 py-1.5 text-[11px] text-muted-foreground">
          <span className="flex items-center gap-1">
            <kbd className="rounded border border-border px-1">↑↓</kbd> {t.palette.navigate}
          </span>
          <span className="flex items-center gap-1">
            <CornerDownLeft className="size-3" aria-hidden /> {t.palette.open}
          </span>
          <span className="ml-auto flex items-center gap-1">
            <Command className="size-3" aria-hidden />K
          </span>
        </div>
      </div>
    </div>,
    document.body,
  )
}

/** Pages added by other features; filled in at the end if their routes exist. */
const EXTRA_PAGES: { to: string; title: string; icon: ComponentType<{ className?: string }>; keywords?: string[] }[] = [
  { to: '/capacity', title: 'Capacity planning', icon: Gauge, keywords: ['exhaustion', 'what-if', 'scenario', 'upgrade', 'load'] },
  { to: '/anomalies', title: 'Anomaly detection', icon: Radar, keywords: ['outage', 'spike', 'detector', 'precision', 'recall'] },
]
