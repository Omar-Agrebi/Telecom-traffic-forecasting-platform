import { useMemo, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { useCells, useDatasets, useValidation } from '@/api/hooks'
import type { Cell, Dataset } from '@/api/types'
import { PageHeader } from '@/components/Layout'
import { Empty, ErrorState, Loading } from '@/components/States'
import { StatusBadge } from '@/components/common'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { Stat } from '@/components/ui/misc'
import { Table, TableBody, TableCell, TableHeader, TableRow, SortableHead } from '@/components/ui/table'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { CellExplorer } from '@/features/data/CellExplorer'
import { DevicesPanel } from '@/features/data/DevicesPanel'
import { EffectsPanel } from '@/features/data/EffectsPanel'
import { LoadPanel } from '@/features/data/LoadPanel'
import { MixPanel } from '@/features/data/MixPanel'
import { NetworkMap } from '@/features/data/NetworkMap'
import { PatternsPanel } from '@/features/data/PatternsPanel'
import { QualityPanel } from '@/features/data/QualityPanel'
import { UploadPanel } from '@/features/data/UploadPanel'
import { ValidationReport } from '@/features/data/ValidationReport'
import { fmt, label, t } from '@/i18n'
import { AREA_COLORS } from '@/lib/chart'
import { fmtDate, fmtInt, fmtNum, fmtPct } from '@/lib/format'
import { sortRows, type SortDir } from '@/lib/utils'

function missingShare(v: ReturnType<typeof useValidation>['data']): string {
  if (!v) return '—'
  const ns = v.nan_share
  if (typeof ns === 'number') return fmtPct(ns, 2)
  if (ns && typeof ns === 'object') {
    const vals = Object.values(ns).filter((x): x is number => typeof x === 'number')
    if (vals.length) return fmtPct(Math.max(...vals), 2)
  }
  if (typeof v.gap_share === 'number') return fmtPct(v.gap_share, 2)
  return '—'
}

type CellKey = 'cell_id' | 'area_type' | 'band' | 'capacity_mbps' | 'mean_load_pct' | 'max_load_pct'

function CellsTable({ cells, onSelect, selected }: { cells: Cell[]; onSelect: (id: string) => void; selected?: string }) {
  const [q, setQ] = useState('')
  const [sort, setSort] = useState<{ k: CellKey; d: SortDir }>({ k: 'mean_load_pct', d: 'desc' })
  const rows = useMemo(() => {
    const f = q.trim().toLowerCase()
    const r = f ? cells.filter((c) => c.cell_id.toLowerCase().includes(f) || String(c.area_type).includes(f)) : cells
    return sortRows(r, (c) => c[sort.k], sort.d)
  }, [cells, q, sort])
  const head = (k: CellKey, l: string, cls?: string) => (
    <SortableHead label={l} className={cls} active={sort.k === k} dir={sort.d} onSort={() => setSort((s) => ({ k, d: s.k === k && s.d === 'desc' ? 'asc' : 'desc' }))} />
  )
  return (
    <Card className="flex flex-col">
      <CardHeader>
        <CardTitle>{t.data.cellList} ({cells.length})</CardTitle>
        <Input placeholder={t.common.search} value={q} onChange={(e) => setQ(e.target.value)} />
      </CardHeader>
      <CardContent className="max-h-[460px] overflow-y-auto p-0">
        <Table>
          <TableHeader className="sticky top-0 bg-card">
            <TableRow>
              {head('cell_id', t.common.cell)}
              {head('area_type', t.data.byArea)}
              {head('band', t.data.band)}
              {head('mean_load_pct', t.data.meanLoad, 'text-right')}
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((c) => (
              <TableRow key={c.cell_id} onClick={() => onSelect(c.cell_id)} className={`cursor-pointer ${c.cell_id === selected ? 'bg-primary-soft' : ''}`}>
                <TableCell className="font-medium">{c.cell_id}</TableCell>
                <TableCell>
                  <span className="inline-flex items-center gap-1.5">
                    <span className="size-2 rounded-full" style={{ background: AREA_COLORS[c.area_type ?? ''] ?? '#888' }} />
                    {label(t.area, c.area_type)}
                  </span>
                </TableCell>
                <TableCell>{c.band}</TableCell>
                <TableCell className="tabular text-right">{fmtPct(c.mean_load_pct)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  )
}

function DatasetView({ dataset, cellId, tab, setTab }: { dataset: Dataset; cellId?: string; tab: string; setTab: (v: string) => void }) {
  const nav = useNavigate()
  const cells = useCells(dataset.status === 'ready' ? dataset.id : undefined)
  const validation = useValidation(dataset.id)
  const list = cells.data?.cells ?? []
  const cell = list.find((c) => c.cell_id === cellId)
  const selectCell = (id: string) => nav(`/data/${dataset.id}/cell/${encodeURIComponent(id)}`)
  const openCell = (id: string) => {
    selectCell(id)
    setTab('explorer')
  }
  const byArea = list.reduce<Record<string, number>>((a, c) => ({ ...a, [c.area_type ?? '?']: (a[c.area_type ?? '?'] ?? 0) + 1 }), {})

  return (
    <div className="flex flex-col gap-4">
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
        <Stat label={t.data.nCells} value={fmtInt(dataset.n_series)} hint={Object.entries(byArea).map(([k, v]) => `${v} ${label(t.area, k).toLowerCase()}`).join(' · ')} />
        <Stat label={t.data.period} value={fmtDate(dataset.start)} hint={`→ ${fmtDate(dataset.end)}`} />
        <Stat label={t.data.baseFreq} value={dataset.base_freq ?? '—'} />
        <Stat label={t.data.rows} value={fmtInt(dataset.n_rows)} />
        <Stat label={t.data.missingShare} value={missingShare(validation.data)} hint={validation.data?.format === 'builtin' ? t.data.missingBuiltin : undefined} />
        <Stat label={t.common.target} value={dataset.default_target ?? '—'} hint={fmt(t.data.columnsCount, { n: dataset.numeric_columns.length, c: dataset.categorical_columns.length })} />
      </div>
      {dataset.status !== 'ready' ? (
        <Card>
          <CardContent className="pt-4">
            {validation.data ? <ValidationReport report={validation.data} /> : <Loading />}
          </CardContent>
        </Card>
      ) : (
        <Tabs value={tab} onValueChange={setTab}>
          <TabsList>
            <TabsTrigger value="map">{t.data.map}</TabsTrigger>
            <TabsTrigger value="patterns">{t.dataX.tabPatterns}</TabsTrigger>
            <TabsTrigger value="load">{t.dataX.tabLoad}</TabsTrigger>
            <TabsTrigger value="effects">{t.dataX.tabEffects}</TabsTrigger>
            <TabsTrigger value="quality">{t.dataX.tabQuality}</TabsTrigger>
            <TabsTrigger value="explorer">{t.data.cellExplorer}</TabsTrigger>
            <TabsTrigger value="devices">{t.data.devices}</TabsTrigger>
            <TabsTrigger value="validation">{t.data.validation}</TabsTrigger>
          </TabsList>
          {cells.error && <ErrorState error={cells.error} onRetry={() => cells.refetch()} />}
          <TabsContent value="map">
            {cells.isLoading ? (
              <Loading />
            ) : (
              <div className="grid grid-cols-1 gap-4 xl:grid-cols-[1fr_380px]">
                <NetworkMap datasetId={dataset.id} cells={list} selected={cellId} onSelect={selectCell} onOpen={openCell} />
                <CellsTable cells={list} selected={cellId} onSelect={selectCell} />
              </div>
            )}
          </TabsContent>
          <TabsContent value="patterns">
            <PatternsPanel datasetId={dataset.id} cells={list} />
          </TabsContent>
          <TabsContent value="load">
            <LoadPanel datasetId={dataset.id} onSelect={openCell} />
          </TabsContent>
          <TabsContent value="effects">
            <EffectsPanel datasetId={dataset.id} cells={list} />
          </TabsContent>
          <TabsContent value="quality">
            <QualityPanel datasetId={dataset.id} onSelect={openCell} />
          </TabsContent>
          <TabsContent value="explorer">
            {cells.isLoading ? (
              <Loading />
            ) : cell ? (
              <CellExplorer dataset={dataset} cell={cell} cellIds={list.map((c) => c.cell_id)} onCellChange={openCell} />
            ) : list.length ? (
              <div className="flex flex-col gap-3">
                <Empty>{t.data.pickCell}</Empty>
                <Select
                  className="w-64"
                  value=""
                  onValueChange={(v) => v && openCell(v)}
                  options={[{ value: '', label: t.data.pickCell }, ...list.map((c) => ({ value: c.cell_id, label: `${c.cell_id} (${label(t.area, c.area_type)})` }))]}
                />
              </div>
            ) : (
              <Empty />
            )}
          </TabsContent>
          <TabsContent value="devices">
            <div className="flex flex-col gap-4">
              <DevicesPanel dataset={dataset} />
              {dataset.has_raw && <MixPanel datasetId={dataset.id} />}
            </div>
          </TabsContent>
          <TabsContent value="validation">
            <Card>
              <CardContent className="pt-4">
                {validation.error ? <ErrorState error={validation.error} /> : validation.data ? <ValidationReport report={validation.data} /> : <Loading />}
              </CardContent>
            </Card>
          </TabsContent>
        </Tabs>
      )}
      {cells.data && !list.length && <Empty>{t.data.noCoords}</Empty>}
      <p className="text-xs text-muted-foreground">
        {cells.data?.units && Object.entries(cells.data.units).map(([k, v]) => `${k}: ${v}`).join(' · ')}
        {cells.data && ` · ${t.data.meanLoad} ${fmtNum((list.reduce((a, c) => a + (c.mean_load_pct ?? 0), 0) / Math.max(1, list.length)) * 100, 1)} %`}
      </p>
    </div>
  )
}

export default function DataPage() {
  const { datasetId, cellId } = useParams()
  const nav = useNavigate()
  const ds = useDatasets()
  const [params, setParams] = useSearchParams()
  const tab = params.get('tab') ?? (cellId ? 'explorer' : 'map')
  const setTab = (v: string) =>
    setParams((p) => {
      const n = new URLSearchParams(p)
      n.set('tab', v)
      return n
    }, { replace: true })
  const [mode, setMode] = useState<'view' | 'upload'>('view')

  const current = ds.data?.find((d) => d.id === datasetId) ?? ds.data?.find((d) => d.status === 'ready') ?? ds.data?.[0]

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title={t.data.title}
        description={t.data.intro}
        actions={
          <>
            {ds.data && current && mode === 'view' && (
              <Select
                className="w-64"
                value={current.id}
                aria-label={t.data.chooseDataset}
                onValueChange={(v) => nav(`/data/${v}`)}
                options={ds.data.map((d) => ({ value: d.id, label: `${d.name} (${d.status})` }))}
              />
            )}
            <Tabs value={mode} onValueChange={(v) => setMode(v as 'view' | 'upload')}>
              <TabsList>
                <TabsTrigger value="view">{t.data.summary}</TabsTrigger>
                <TabsTrigger value="upload">{t.data.upload}</TabsTrigger>
              </TabsList>
            </Tabs>
          </>
        }
      />
      {mode === 'upload' ? (
        <UploadPanel />
      ) : ds.isLoading ? (
        <Loading />
      ) : ds.error ? (
        <ErrorState error={ds.error} onRetry={() => ds.refetch()} />
      ) : !current ? (
        <Empty>{t.home.datasetMissing}</Empty>
      ) : (
        <>
          <div className="flex items-center gap-2 text-sm">
            <span className="font-medium">{current.name}</span>
            <StatusBadge status={current.status} />
            <span className="text-muted-foreground">{current.id}</span>
          </div>
          <DatasetView key={current.id} dataset={current} cellId={cellId} tab={tab} setTab={setTab} />
        </>
      )}
    </div>
  )
}
