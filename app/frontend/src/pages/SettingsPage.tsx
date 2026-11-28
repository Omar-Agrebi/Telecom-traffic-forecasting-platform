import { useMemo, type ReactNode } from 'react'
import { useCalendar, useSystem, useSystemBasic } from '@/api/hooks'
import { PageHeader } from '@/components/Layout'
import { Empty, ErrorState, Loading, RowsSkeleton } from '@/components/States'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Switch } from '@/components/ui/checkbox'
import { Alert } from '@/components/ui/misc'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { useTheme } from '@/hooks/useTheme'
import { dictionaries, label, lang, t } from '@/i18n'
import { fmtDate } from '@/lib/format'

type Obj = Record<string, unknown>

function Value({ v }: { v: unknown }): ReactNode {
  if (v == null) return <span className="text-muted-foreground">—</span>
  if (typeof v === 'boolean') return <Badge variant={v ? 'success' : 'muted'}>{v ? t.common.yes : t.common.no}</Badge>
  if (typeof v === 'string' && /^(reachable|ok)$/i.test(v)) return <Badge variant="success">{v}</Badge>
  if (typeof v === 'string' && /unreachable|error|fail/i.test(v)) return <Badge variant="destructive">{v}</Badge>
  if (Array.isArray(v)) return <span>{v.map(String).join(', ')}</span>
  if (typeof v === 'object') return <KV obj={v as Obj} nested />
  return <span className="break-all">{String(v)}</span>
}

function KV({ obj, nested = false }: { obj: Obj; nested?: boolean }) {
  const entries = Object.entries(obj)
  if (!entries.length) return <span className="text-muted-foreground">—</span>
  return (
    <dl className={nested ? 'grid grid-cols-[minmax(110px,auto)_1fr] gap-x-3 gap-y-1 text-xs' : 'grid grid-cols-[minmax(140px,auto)_1fr] gap-x-4 gap-y-2 text-sm'}>
      {entries.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-muted-foreground">{k}</dt>
          <dd className="min-w-0">
            <Value v={v} />
          </dd>
        </div>
      ))}
    </dl>
  )
}

export default function SettingsPage() {
  const cal = useCalendar()
  const sys = useSystem() // slow: GPU probe (torch import) and Open-Meteo reachability
  const basic = useSystemBasic() // fast: versions, CPU, RAM, storage
  const { dark, setDark } = useTheme()
  const s = (sys.data ?? basic.data) as Obj | undefined

  const periods = useMemo(() => [...(cal.data?.periods ?? [])].sort((a, b) => a.start.localeCompare(b.start)), [cal.data])
  const versions = (s?.versions ?? null) as Obj | null
  const weather = (s?.weather_api ?? null) as Obj | null
  const storage = (s?.storage ?? null) as Obj | null
  const hardware = s ? ({ cpu: s.cpu, ram: s.ram, ...(s.gpu ? { gpu: s.gpu } : {}) } as Obj) : null

  return (
    <div className="flex flex-col gap-4">
      <PageHeader title={t.settings.title} />
      <div className="grid gap-4 xl:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>{t.settings.sources}</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-col gap-4">
            {basic.error && sys.error ? (
              <ErrorState error={basic.error} onRetry={() => basic.refetch()} />
            ) : (
              <>
                {typeof s?.builtin_dataset_error === 'string' && <Alert variant="warning" title={t.home.datasetMissing}>{s.builtin_dataset_error}</Alert>}
                <div>
                  <h4 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Open-Meteo</h4>
                  {sys.isLoading ? (
                    <div>
                      <RowsSkeleton rows={3} />
                      <p className="mt-2 text-xs text-muted-foreground">{t.ux.checkingApis}</p>
                    </div>
                  ) : sys.error ? (
                    <ErrorState error={sys.error} onRetry={() => sys.refetch()} />
                  ) : weather ? (
                    <KV obj={weather} />
                  ) : (
                    <Empty className="py-3">{t.common.notAvailable}</Empty>
                  )}
                </div>
                <div>
                  <h4 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Storage</h4>
                  {basic.isLoading && !storage ? <RowsSkeleton rows={2} /> : storage ? <KV obj={storage} /> : <Empty className="py-3">{t.common.notAvailable}</Empty>}
                </div>
                <p className="text-xs text-muted-foreground">{t.settings.sourcesNote}</p>
              </>
            )}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>{t.settings.hardware}</CardTitle>
          </CardHeader>
          <CardContent>
            {basic.isLoading && !hardware ? <RowsSkeleton rows={4} /> : hardware ? <KV obj={hardware} /> : null}
            {sys.isLoading && hardware && (
              <p className="mt-2 flex items-center gap-1.5 text-xs text-muted-foreground">
                <Loading label={t.ux.probingGpu} className="py-0" />
              </p>
            )}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>{t.settings.versions}</CardTitle>
          </CardHeader>
          <CardContent>
            {basic.isLoading && !versions ? (
              <RowsSkeleton rows={4} />
            ) : versions ? (
              <div className="grid grid-cols-2 gap-x-4 gap-y-1.5 text-sm sm:grid-cols-3">
                {Object.entries(versions).map(([k, v]) => (
                  <div key={k} className="flex items-baseline justify-between gap-2 border-b border-border/60 py-1">
                    <span className="text-muted-foreground">{k}</span>
                    <span className="tabular font-mono text-xs">{v == null ? '—' : String(v)}</span>
                  </div>
                ))}
              </div>
            ) : (
              <Empty className="py-3">{t.common.notAvailable}</Empty>
            )}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>{t.settings.about}</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-col gap-4 text-sm">
            <p className="text-muted-foreground">{t.settings.aboutText}</p>
            <div className="flex flex-wrap items-center gap-6">
              <Switch checked={dark} onCheckedChange={setDark} label={`${t.settings.theme}: ${dark ? t.settings.dark : t.settings.light}`} />
              <span>
                {t.settings.language}: <Badge variant="outline">{lang}</Badge>{' '}
                <span className="text-xs text-muted-foreground">({Object.keys(dictionaries).join(', ')})</span>
              </span>
            </div>
            <p className="text-xs text-muted-foreground">{t.app.timezoneNote}</p>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>{t.settings.calendar}</CardTitle>
          {cal.data && (
            <CardDescription>
              {t.settings.weekend}: {cal.data.weekend.join(', ')}
            </CardDescription>
          )}
        </CardHeader>
        <CardContent>
          {cal.isLoading ? (
            <RowsSkeleton rows={6} />
          ) : cal.error ? (
            <ErrorState error={cal.error} onRetry={() => cal.refetch()} />
          ) : cal.data ? (
            <div className="grid gap-4 lg:grid-cols-2">
              <div>
                <h4 className="mb-2 text-sm font-semibold">{t.settings.specialDays}</h4>
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>{t.settings.date}</TableHead>
                      <TableHead>{t.settings.weekday}</TableHead>
                      <TableHead>{t.settings.kind}</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {cal.data.special_days.map((d) => (
                      <TableRow key={d.date}>
                        <TableCell className="tabular">{fmtDate(d.date)}</TableCell>
                        <TableCell className="text-muted-foreground">{new Date(`${d.date}T12:00:00Z`).toLocaleDateString('en-GB', { weekday: 'long', timeZone: 'UTC' })}</TableCell>
                        <TableCell>
                          <Badge variant={d.kind === 'eid' ? 'info' : 'success'}>{label(t.specialDay, d.kind)}</Badge>
                          {d.name && <span className="ml-2 text-xs text-muted-foreground">{d.name}</span>}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
              <div>
                <h4 className="mb-2 text-sm font-semibold">{t.settings.periods}</h4>
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>{t.common.period}</TableHead>
                      <TableHead>{t.settings.start}</TableHead>
                      <TableHead>{t.settings.end}</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {periods.map((p) => (
                      <TableRow key={`${p.period}-${p.start}`}>
                        <TableCell>
                          <Badge variant="soft">{label(t.periodName, p.period)}</Badge>
                        </TableCell>
                        <TableCell className="tabular">{fmtDate(p.start)}</TableCell>
                        <TableCell className="tabular">{fmtDate(p.end)}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
            </div>
          ) : null}
        </CardContent>
      </Card>
    </div>
  )
}
