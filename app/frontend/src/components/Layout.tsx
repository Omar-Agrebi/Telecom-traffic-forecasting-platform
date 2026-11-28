import { Fragment, useEffect, useState, type ReactNode } from 'react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import { Activity, Radar, BarChart3, ChevronRight, Database, FlaskConical, GitCompare, BookOpen, Home, Menu, Moon, Search, Settings, Sun, TriangleAlert, X } from 'lucide-react'
import { Gauge } from 'lucide-react'
import { useHealth } from '@/api/hooks'
import { useTheme } from '@/hooks/useTheme'
import { t } from '@/i18n'
import { cn } from '@/lib/utils'
import { Tooltip } from '@/components/ui/misc'
import { Toaster } from '@/components/Toaster'
import { CommandPalette } from '@/components/CommandPalette'
import { openPalette } from '@/lib/palette'
import { Shortcuts } from '@/components/Shortcuts'

const NAV = [
  { to: '/', label: t.nav.home, icon: Home, end: true },
  { to: '/data', label: t.nav.data, icon: Database },
  { to: '/experiments/new', label: t.nav.newExperiment, icon: FlaskConical },
  { to: '/experiments', label: t.nav.experiments, icon: BarChart3, end: true },
  { to: '/compare', label: t.nav.compare, icon: GitCompare },
  { to: '/anomalies', label: t.anomaly.navLabel, icon: Radar },
  { to: '/forecast', label: t.nav.forecast, icon: Activity },
  { to: '/capacity', label: t.capacity.nav, icon: Gauge },
  { to: '/methodology', label: t.method.title, icon: BookOpen },
  { to: '/settings', label: t.nav.settings, icon: Settings },
]

/** Browser-tab title and breadcrumb trail for a pathname. */
function routeInfo(path: string): { title: string; crumbs: { label: string; to?: string }[] } {
  const seg = path.split('/').filter(Boolean)
  const home = { title: t.nav.home, crumbs: [] }
  if (!seg.length) return home
  const [a, b, c] = seg
  const top: Record<string, { label: string; to: string }> = {
    data: { label: t.nav.data, to: '/data' },
    experiments: { label: t.nav.experiments, to: '/experiments' },
    compare: { label: t.nav.compare, to: '/compare' },
    anomalies: { label: t.anomaly.navLabel, to: '/anomalies' },
    forecast: { label: t.nav.forecast, to: '/forecast' },
    capacity: { label: t.capacity.nav, to: '/capacity' },
    settings: { label: t.nav.settings, to: '/settings' },
    methodology: { label: t.method.title, to: '/methodology' },
  }
  const base = top[a]
  if (!base) return { title: t.app.notFound, crumbs: [] }
  if (a === 'experiments' && b === 'new') return { title: t.nav.newExperiment, crumbs: [{ label: t.nav.experiments, to: base.to }, { label: t.nav.newExperiment }] }
  if (!b) return { title: base.label, crumbs: [] }
  const crumbs: { label: string; to?: string }[] = [{ label: base.label, to: base.to }]
  if (a === 'experiments' && c === 'run') {
    crumbs.push({ label: b, to: `/experiments/${b}` }, { label: t.ux.runCrumb })
    return { title: `${t.ux.runCrumb} ${b}`, crumbs }
  }
  crumbs.push({ label: b })
  return { title: `${base.label} ${b}`, crumbs }
}

function Breadcrumbs({ crumbs }: { crumbs: { label: string; to?: string }[] }) {
  if (!crumbs.length) return null
  return (
    <nav aria-label={t.ux.breadcrumb} className="mb-3 flex flex-wrap items-center gap-1 text-xs text-muted-foreground">
      {crumbs.map((c, i) => (
        <Fragment key={i}>
          {i > 0 && <ChevronRight className="size-3" aria-hidden />}
          {c.to ? (
            <Link to={c.to} className="rounded px-0.5 hover:text-foreground hover:underline">
              {c.label}
            </Link>
          ) : (
            <span aria-current="page" className="font-medium text-foreground">
              {c.label}
            </span>
          )}
        </Fragment>
      ))}
    </nav>
  )
}

function NavItems({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <nav className="flex flex-col gap-0.5">
      {NAV.map((n) => (
        <NavLink
          key={n.to}
          to={n.to}
          end={n.end}
          onClick={onNavigate}
          className={({ isActive }) =>
            cn(
              'relative flex items-center gap-2.5 rounded-md px-3 py-2 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
              isActive
                ? 'bg-primary-soft text-primary before:absolute before:inset-y-1.5 before:left-0 before:w-0.5 before:rounded-full before:bg-primary'
                : 'text-muted-foreground hover:bg-accent hover:text-foreground',
            )
          }
        >
          <n.icon className="size-4" aria-hidden />
          {n.label}
        </NavLink>
      ))}
    </nav>
  )
}

function HealthDot() {
  const h = useHealth()
  const down = !!h.error
  const builtinMsg = (h.data?.builtin_dataset as { available?: boolean; message?: string } | undefined)?.message
  return (
    <Tooltip content={down ? t.app.backendDownHint : (builtinMsg ?? t.app.backendOk)} side="top">
      <span className="flex items-center gap-2 text-xs text-muted-foreground">
        <span className={cn('inline-block size-2 rounded-full', down ? 'bg-destructive' : builtinMsg ? 'bg-warning' : h.data ? 'bg-success' : 'bg-border')} />
        {down ? t.app.backendDown : builtinMsg ? <TriangleAlert className="size-3 text-warning" /> : t.app.backendOk}
      </span>
    </Tooltip>
  )
}

function Brand() {
  return (
    <div className="flex items-center gap-2.5">
      <span className="flex size-8 items-center justify-center rounded-lg bg-primary text-primary-foreground">
        <Activity className="size-4" />
      </span>
      <div className="leading-tight">
        <div className="text-sm font-semibold">{t.app.title}</div>
        <div className="text-[11px] text-muted-foreground">{t.app.subtitle}</div>
      </div>
    </div>
  )
}

function SearchButton({ compact }: { compact?: boolean }) {
  return (
    <button type="button" onClick={openPalette} aria-label={t.palette.search} title={t.palette.title + ' (Ctrl+K)'} className={cn('flex cursor-pointer items-center gap-2 rounded-md text-muted-foreground hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring', compact ? 'p-1.5' : 'w-full border border-border px-2.5 py-1.5 text-xs')}>
      <Search className="size-4" aria-hidden />
      {!compact && (
        <>
          <span>{t.palette.search}</span>
          <kbd className="ml-auto rounded border border-border px-1 text-[10px]">Ctrl K</kbd>
        </>
      )}
    </button>
  )
}

function ThemeButton() {
  const { dark, toggle } = useTheme()
  return (
    <button type="button" onClick={toggle} aria-label={t.app.theme} title={t.app.theme} className="cursor-pointer rounded-md p-1.5 text-muted-foreground hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
      {dark ? <Sun className="size-4" /> : <Moon className="size-4" />}
    </button>
  )
}

export function Layout() {
  const [open, setOpen] = useState(false)
  const loc = useLocation()
  const info = routeInfo(loc.pathname)
  useEffect(() => {
    document.title = `${info.title} · ${t.app.title}`
  }, [info.title])
  return (
    <div className="flex min-h-full">
      <a href="#main" className="sr-only z-[4000] rounded-md bg-primary px-3 py-2 text-primary-foreground focus:not-sr-only focus:fixed focus:top-2 focus:left-2">
        {t.ux.skipToContent}
      </a>
      <Toaster />
      <CommandPalette />
      <Shortcuts />
      <aside className="sticky top-0 hidden h-screen w-60 shrink-0 flex-col justify-between border-r border-border bg-card p-3 lg:flex">
        <div className="flex flex-col gap-5">
          <div className="px-1 pt-1">
            <Brand />
          </div>
          <SearchButton />
          <NavItems />
        </div>
        <div className="flex flex-col gap-2 px-2 pb-1">
          <div className="flex items-center justify-between">
            <HealthDot />
            <ThemeButton />
          </div>
          <span className="text-[11px] text-muted-foreground">{t.app.timezoneNote}</span>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-[1000] flex items-center justify-between border-b border-border bg-card px-4 py-2 lg:hidden">
          <Brand />
          <div className="flex items-center gap-1">
            <SearchButton compact />
            <ThemeButton />
            <button type="button" aria-label={t.app.menu} aria-expanded={open} className="cursor-pointer rounded-md p-1.5 hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring" onClick={() => setOpen((o) => !o)}>
              {open ? <X className="size-5" /> : <Menu className="size-5" />}
            </button>
          </div>
        </header>
        {open && (
          <div className="border-b border-border bg-card p-3 lg:hidden">
            <NavItems onNavigate={() => setOpen(false)} />
            <div className="mt-3 px-2">
              <HealthDot />
            </div>
          </div>
        )}
        <main id="main" key={loc.pathname.startsWith('/forecast') ? '/forecast' : loc.pathname} className="mx-auto w-full min-w-0 max-w-[1400px] flex-1 p-4 md:p-6">
          <Breadcrumbs crumbs={info.crumbs} />
          <Outlet />
        </main>
      </div>
    </div>
  )
}

export function PageHeader({ title, description, actions }: { title: ReactNode; description?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div className="min-w-0">
        <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
        {description && <p className="mt-1 max-w-3xl text-sm text-muted-foreground">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  )
}
