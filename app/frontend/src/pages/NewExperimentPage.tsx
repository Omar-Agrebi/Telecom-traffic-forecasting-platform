import { useDeferredValue, useMemo, useState, type ReactNode } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { Check, ChevronLeft, ChevronRight, Clock, Play, Rocket, TriangleAlert, Zap } from 'lucide-react'
import { useCells, useCreateExperiment, useDatasets, useEstimate, useModels } from '@/api/hooks'
import type { Cell, ExperimentConfig, Freq, ModelInfo } from '@/api/types'
import { PageHeader } from '@/components/Layout'
import { CellMap } from '@/components/CellMap'
import { CapabilityChips } from '@/components/common'
import { Empty, ErrorState, Loading } from '@/components/States'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Checkbox, Switch } from '@/components/ui/checkbox'
import { Field, Input } from '@/components/ui/input'
import { Alert, Tooltip } from '@/components/ui/misc'
import { Select } from '@/components/ui/select'
import { Table, TableBody, TableCell, TableRow } from '@/components/ui/table'
import { fmt, label, t } from '@/i18n'
import { AREA_COLORS } from '@/lib/chart'
import { errorMessage } from '@/lib/errors'
import { toast } from '@/lib/toast'
import { parseTs, stepsToHuman } from '@/lib/format'
import { cn } from '@/lib/utils'

const PER_DAY: Record<Freq, number> = { '15min': 96, h: 24, D: 1 }
const LOCKED_FROM = '2026-10-01'
const FAMILY_ORDER = ['baseline', 'statistical', 'machine_learning', 'deep_learning', 'foundation']
const KNOWN_FUTURE = ['is_weekend', 'special_day', 'period', 'local_event']
const FORECASTABLE = ['temperature_c', 'precip_mm']
const PAST_ONLY = ['active_devices', 'avg_rsrp_dbm', 'load_pct', 'dl_mb', 'ul_mb']
const DEFAULT_PAST_ONLY = ['active_devices', 'avg_rsrp_dbm']
const STATIC = ['bandwidth_mhz', 'capacity_mbps', 'zone_dl_mbps', 'area_type', 'band', 'zone_coverage']
const AREAS = ['urban', 'suburban', 'rural', 'campus']
const TRAIN_WINDOW_KEYS = ['baseline', 'statistical', 'prophet', 'machine_learning', 'deep_learning']
const DEFAULT_TRAIN_WINDOWS: Record<string, string> = { baseline: '8', statistical: '8', prophet: '8', machine_learning: '', deep_learning: '' }

const STEPS = ['dataset', 'cells', 'timing', 'models', 'preset', 'covariates', 'missing', 'summary'] as const
type StepKey = (typeof STEPS)[number]

type CellsMode = 'all' | 'area' | 'map' | 'list'
type PresetKind = 'quick' | 'standard' | 'custom'

interface WState {
  name: string
  datasetId: string
  target: string
  cellsMode: CellsMode
  areaTypes: string[]
  picked: string[]
  listText: string
  nCells: string
  freq: Freq
  horizon: number
  step: number
  refit: number
  trainStart: string
  evalStart: string
  evalEnd: string
  valStart: string
  valEnd: string
  finalEval: boolean
  models: string[] | null // null = default selection (every available, non-optional model)
  presetKind: PresetKind
  paramPreset: 'fast' | 'standard'
  covUse: boolean
  covStudy: boolean
  knownFuture: string[]
  forecastable: string[]
  pastOnly: string[]
  lagsText: string
  static: string[]
  missing: 'none' | 'linear' | 'seasonal'
  trainWindows: Record<string, string>
  foundationContext: number
}

type EffState = WState & { models: string[] }

const INITIAL: WState = {
  name: '',
  datasetId: 'builtin',
  target: 'traffic_mb',
  cellsMode: 'all',
  areaTypes: [],
  picked: [],
  listText: '',
  nCells: '',
  freq: 'h',
  horizon: 24,
  step: 24,
  refit: 168,
  trainStart: '2025-11-01',
  evalStart: '2026-09-03',
  evalEnd: '2026-09-30',
  valStart: '2026-08-20',
  valEnd: '2026-09-02',
  finalEval: false,
  models: null,
  presetKind: 'standard',
  paramPreset: 'standard',
  covUse: true,
  covStudy: true,
  knownFuture: [...KNOWN_FUTURE],
  forecastable: [...FORECASTABLE],
  pastOnly: [...DEFAULT_PAST_ONLY],
  lagsText: '',
  static: [...STATIC],
  missing: 'seasonal',
  trainWindows: { ...DEFAULT_TRAIN_WINDOWS },
  foundationContext: 512,
}

function parseList(text: string): string[] {
  return Array.from(new Set(text.split(/[\s,;]+/).map((s) => s.trim()).filter(Boolean)))
}

function parseLags(text: string): number[] | null {
  const xs = text.split(/[\s,;]+/).filter(Boolean).map(Number)
  return xs.length ? xs : null
}

function originsInfo(s: EffState) {
  const days = (parseTs(s.evalEnd) - parseTs(s.evalStart)) / 86400000 + 1
  if (!Number.isFinite(days) || days <= 0) return { origins: 0, refits: 0 }
  const steps = days * PER_DAY[s.freq] - s.horizon + 1
  const origins = Math.max(0, Math.floor((steps - 1) / Math.max(1, s.step)) + 1)
  const refits = Math.max(1, Math.ceil((origins * s.step) / Math.max(1, s.refit)))
  return { origins, refits: origins ? refits : 0 }
}

function buildConfig(s: EffState, cellIds: string[]): ExperimentConfig {
  const cfg: ExperimentConfig = {
    dataset_id: s.datasetId,
    target: s.target,
    freq: s.freq,
    horizon: s.horizon,
    step: s.step,
    refit_every: s.refit,
    train_start: s.trainStart || null,
    eval_start: s.evalStart,
    eval_end: s.evalEnd,
    validation_start: s.valStart,
    validation_end: s.valEnd,
    final_evaluation: s.finalEval,
    models: s.models,
    preset: s.paramPreset,
    missing: s.missing,
    covariates: {
      use: s.covUse,
      study: s.covUse && s.covStudy,
      spec: s.covUse
        ? {
            known_future: s.knownFuture,
            forecastable: s.forecastable,
            past_only: s.pastOnly.filter((c) => c !== s.target),
            past_only_lags: parseLags(s.lagsText),
            static: s.static,
          }
        : null,
    },
    train_windows_weeks: Object.fromEntries(TRAIN_WINDOW_KEYS.map((k) => [k, s.trainWindows[k] ? Number(s.trainWindows[k]) : null])),
    foundation_context: s.foundationContext,
  }
  if (s.name.trim()) cfg.name = s.name.trim()
  if (s.cellsMode === 'area' && s.areaTypes.length) cfg.area_types = s.areaTypes
  if (s.cellsMode === 'map' && s.picked.length) cfg.cells = s.picked
  if (s.cellsMode === 'list') cfg.cells = parseList(s.listText).filter((c) => cellIds.includes(c))
  if (s.nCells && Number(s.nCells) > 0) cfg.n_cells = Number(s.nCells)
  return cfg
}

function validate(s: EffState, cellIds: string[]): Partial<Record<StepKey, string>> {
  const e: Partial<Record<StepKey, string>> = {}
  if (s.cellsMode === 'area' && !s.areaTypes.length) e.cells = t.wizard.cellsArea
  if (s.cellsMode === 'map' && !s.picked.length) e.cells = t.wizard.mapHint
  if (s.cellsMode === 'list') {
    const xs = parseList(s.listText)
    const unknown = xs.filter((c) => !cellIds.includes(c))
    if (!xs.length) e.cells = t.wizard.listPlaceholder
    else if (unknown.length) e.cells = fmt(t.wizard.unknownCells, { ids: unknown.slice(0, 8).join(', ') })
  }
  if (!s.finalEval && s.evalEnd >= LOCKED_FROM) e.timing = t.wizard.octoberLocked
  if (s.evalEnd < s.evalStart) e.timing = `${t.wizard.evalWindow}: end < start`
  if (s.horizon < 1 || s.step < 1 || s.refit < 1) e.timing = `${t.wizard.horizon} / ${t.wizard.step} / ${t.wizard.refit} ≥ 1`
  if (!s.models.length) e.models = t.wizard.noModels
  const lags = parseLags(s.lagsText)
  if (s.covUse && lags && lags.some((k) => !Number.isFinite(k) || k < s.horizon)) e.covariates = fmt(t.wizard.lagsError, { h: s.horizon })
  return e
}

function Section({ title, children, description }: { title: string; description?: ReactNode; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-3">
      <div>
        <h3 className="text-sm font-semibold">{title}</h3>
        {description && <p className="text-xs text-muted-foreground">{description}</p>}
      </div>
      {children}
    </div>
  )
}

function ChoiceCard({ active, onClick, title, desc }: { active: boolean; onClick: () => void; title: string; desc: string }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        'flex cursor-pointer flex-col gap-1 rounded-lg border p-3 text-left transition-colors',
        active ? 'border-primary bg-primary-soft' : 'border-border bg-card hover:bg-accent',
      )}
    >
      <span className="flex items-center gap-2 text-sm font-semibold">
        {active && <Check className="size-4 text-primary" />}
        {title}
      </span>
      <span className="text-xs text-muted-foreground">{desc}</span>
    </button>
  )
}

function toggle(list: string[], v: string, on: boolean) {
  return on ? Array.from(new Set([...list, v])) : list.filter((x) => x !== v)
}

function CheckList({ options, value, onChange, available }: { options: string[]; value: string[]; onChange: (v: string[]) => void; available?: string[] }) {
  return (
    <div className="flex flex-wrap gap-x-5 gap-y-2">
      {options.map((o) => {
        const dis = available ? !available.includes(o) && o !== 'is_weekend' : false
        return <Checkbox key={o} label={o} checked={value.includes(o) && !dis} disabled={dis} onCheckedChange={(on) => onChange(toggle(value, o, on))} />
      })}
    </div>
  )
}

function presetPatch(k: PresetKind, d: number): Partial<WState> {
  if (k === 'quick')
    return { presetKind: k, paramPreset: 'fast', cellsMode: 'all', nCells: '10', evalStart: '2026-09-24', evalEnd: '2026-09-30', step: d, refit: 7 * d, finalEval: false }
  if (k === 'standard')
    return { presetKind: k, paramPreset: 'standard', cellsMode: 'all', nCells: '', evalStart: '2026-09-03', evalEnd: '2026-09-30', step: d, refit: 7 * d, finalEval: false }
  return { presetKind: k }
}

export default function NewExperimentPage() {
  const nav = useNavigate()
  const [params] = useSearchParams()
  const [raw, setS] = useState<WState>(() => {
    const base: WState = { ...INITIAL, datasetId: params.get('dataset') ?? INITIAL.datasetId }
    const p = params.get('preset')
    return p === 'quick' || p === 'standard' ? { ...base, ...presetPatch(p, PER_DAY[base.freq]) } : base
  })
  const [stepIdx, setStepIdx] = useState(0)
  const set = (p: Partial<WState>) => setS((o) => ({ ...o, ...p }))
  const step = STEPS[stepIdx]

  const datasets = useDatasets()
  const models = useModels()
  const cellsQ = useCells(raw.datasetId)
  const create = useCreateExperiment()

  const dataset = datasets.data?.find((d) => d.id === raw.datasetId)
  const cells: Cell[] = useMemo(() => cellsQ.data?.cells ?? [], [cellsQ.data])
  const cellIds = useMemo(() => cells.map((c) => c.cell_id), [cells])

  const defaultModels = useMemo(() => (models.data ?? []).filter((m) => m.available && !m.optional).map((m) => m.name), [models.data])
  const eff: EffState = useMemo(
    () => ({
      ...raw,
      models: raw.models ?? defaultModels,
      target: dataset && !dataset.numeric_columns.includes(raw.target) ? (dataset.default_target ?? raw.target) : raw.target,
    }),
    [raw, defaultModels, dataset],
  )
  const s = eff

  const errors = validate(s, cellIds)
  const info = originsInfo(s)
  const cfg = useMemo(() => buildConfig(s, cellIds), [s, cellIds])
  const deferredCfg = useDeferredValue(cfg)
  const est = useEstimate(!Object.keys(errors).length ? deferredCfg : null)
  const perModel = useMemo(() => {
    const m: Record<string, string> = {}
    for (const r of est.data?.per_model ?? []) m[r.variant] = r.human
    return m
  }, [est.data])

  const setFreq = (f: Freq) => {
    const d = PER_DAY[f]
    set({ freq: f, horizon: f === 'D' ? 7 : d, step: d, refit: 7 * d })
  }

  const applyPreset = (k: PresetKind) => set(presetPatch(k, PER_DAY[s.freq]))

  const setFinal = (v: boolean) =>
    v ? set({ finalEval: true, evalStart: LOCKED_FROM, evalEnd: '2026-10-31' }) : set({ finalEval: false, evalStart: '2026-09-03', evalEnd: '2026-09-30' })

  const grouped = useMemo(() => {
    const g: Record<string, ModelInfo[]> = {}
    for (const m of models.data ?? []) (g[m.family] ??= []).push(m)
    return FAMILY_ORDER.filter((f) => g[f]).map((f) => [f, g[f]] as const)
  }, [models.data])

  const nVariants = (models.data ?? []).reduce((n, m) => {
    if (!s.models.includes(m.name)) return n
    return n + (s.covUse && s.covStudy && m.supports_exog ? 2 : 1)
  }, 0)

  const submit = () =>
    create.mutate(cfg, {
      onSuccess: (e) => {
        toast.success(fmt(t.ux.experimentQueued, { name: e.name }))
        nav(`/experiments/${e.id}/run`)
      },
    })

  const picked = new Set(s.picked)

  return (
    <div className="flex flex-col gap-4">
      <PageHeader title={t.wizard.title} description={t.wizard.intro} />
      <div className="flex flex-wrap items-stretch gap-3">
        {(['quick', 'standard'] as const).map((k) => (
          <button
            key={k}
            type="button"
            onClick={() => applyPreset(k)}
            aria-pressed={s.presetKind === k}
            className={cn(
              'flex min-w-56 flex-1 cursor-pointer items-center gap-3 rounded-lg border p-3 text-left transition-colors sm:flex-none',
              s.presetKind === k ? 'border-primary bg-primary-soft' : 'border-border bg-card hover:bg-accent',
            )}
          >
            {k === 'quick' ? <Zap className="size-5 text-primary" aria-hidden /> : <Rocket className="size-5 text-primary" aria-hidden />}
            <span className="flex flex-col">
              <span className="text-sm font-semibold">{k === 'quick' ? t.wizard.presetQuick : t.wizard.presetStandard}</span>
              <span className="text-xs text-muted-foreground">{k === 'quick' ? t.ux.presetQuickShort : t.ux.presetStandardShort}</span>
            </span>
          </button>
        ))}
        <div className="ml-auto flex min-w-56 items-center gap-3 rounded-lg border border-border bg-card p-3" aria-live="polite">
          <Clock className="size-5 text-muted-foreground" aria-hidden />
          <span className="flex flex-col">
            <span className="text-xs text-muted-foreground">{t.wizard.estimate}</span>
            <span className="text-sm font-semibold">
              {est.isFetching && !est.data ? t.wizard.estimating : est.data ? est.data.total_human : '—'}
              {est.data && <span className="ml-2 text-xs font-normal text-muted-foreground">{fmt(t.wizard.origins, { n: est.data.n_origins, r: est.data.n_refits })}</span>}
            </span>
            {est.data && <span className="text-[11px] text-muted-foreground">{est.data.calibrated ? t.wizard.calibrated : t.wizard.uncalibrated}</span>}
          </span>
        </div>
      </div>
      <div className="grid gap-4 lg:grid-cols-[220px_1fr]">
        <nav className="flex gap-1 overflow-x-auto lg:flex-col">
          {STEPS.map((k, i) => (
            <button
              key={k}
              type="button"
              onClick={() => setStepIdx(i)}
              className={cn(
                'flex shrink-0 cursor-pointer items-center gap-2 rounded-md px-3 py-2 text-left text-sm transition-colors',
                i === stepIdx ? 'bg-primary-soft font-medium text-primary' : 'text-muted-foreground hover:bg-accent',
              )}
            >
              <span
                className={cn(
                  'flex size-5 items-center justify-center rounded-full border text-[11px]',
                  i === stepIdx ? 'border-primary bg-primary text-primary-foreground' : i < stepIdx ? 'border-success text-success' : 'border-border',
                )}
              >
                {i < stepIdx && !errors[k] ? <Check className="size-3" /> : i + 1}
              </span>
              {t.wizard.steps[k]}
              {errors[k] && <TriangleAlert className="size-3.5 text-warning" />}
            </button>
          ))}
        </nav>

        <Card>
          <CardHeader>
            <CardTitle>{t.wizard.steps[step]}</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-col gap-5">
            {step === 'dataset' && (
              <>
                {datasets.error && <ErrorState error={datasets.error} />}
                <div className="grid gap-3 md:grid-cols-3">
                  <Field label={t.common.dataset}>
                    <Select
                      value={s.datasetId}
                      onValueChange={(v) => set({ datasetId: v, picked: [], listText: '' })}
                      options={(datasets.data ?? []).map((d) => ({
                        value: d.id,
                        label: `${d.name}${d.status !== 'ready' ? ` (${d.status})` : ''}`,
                        disabled: d.status !== 'ready',
                      }))}
                    />
                  </Field>
                  <Field label={t.wizard.target}>
                    <Select value={s.target} onValueChange={(v) => set({ target: v })} options={(dataset?.numeric_columns ?? [s.target]).map((c) => ({ value: c, label: c }))} />
                  </Field>
                  <Field label={t.wizard.name}>
                    <Input value={s.name} placeholder={t.wizard.namePlaceholder} onChange={(e) => set({ name: e.target.value })} />
                  </Field>
                </div>
                {dataset && (
                  <p className="text-xs text-muted-foreground">
                    {dataset.n_series} {t.common.cells} · {dataset.start?.slice(0, 10)} → {dataset.end?.slice(0, 10)} · {dataset.base_freq}
                  </p>
                )}
              </>
            )}

            {step === 'cells' && (
              <>
                <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
                  {(['all', 'area', 'map', 'list'] as CellsMode[]).map((m) => (
                    <ChoiceCard
                      key={m}
                      active={s.cellsMode === m}
                      onClick={() => set({ cellsMode: m })}
                      title={{ all: t.wizard.cellsAll, area: t.wizard.cellsArea, map: t.wizard.cellsMap, list: t.wizard.cellsList }[m]}
                      desc={m === 'all' ? `${cells.length} ${t.common.cells}` : m === 'map' ? t.wizard.mapHint : m === 'list' ? t.wizard.listPlaceholder : AREAS.map((a) => label(t.area, a)).join(', ')}
                    />
                  ))}
                </div>
                {cellsQ.isLoading && <Loading />}
                {cellsQ.error && <ErrorState error={cellsQ.error} />}
                {s.cellsMode === 'area' && (
                  <div className="flex flex-wrap gap-4">
                    {AREAS.map((a) => (
                      <Checkbox
                        key={a}
                        checked={s.areaTypes.includes(a)}
                        onCheckedChange={(on) => set({ areaTypes: toggle(s.areaTypes, a, on) })}
                        label={`${label(t.area, a)} (${cells.filter((c) => c.area_type === a).length})`}
                      />
                    ))}
                  </div>
                )}
                {s.cellsMode === 'map' && (
                  <div className="flex flex-col gap-2">
                    <div className="flex items-center gap-2 text-sm">
                      <Badge variant="soft">{fmt(t.wizard.selectedCells, { n: s.picked.length })}</Badge>
                      <Button size="sm" variant="ghost" onClick={() => set({ picked: [] })}>
                        {t.common.clear}
                      </Button>
                    </div>
                    <CellMap
                      height={420}
                      points={cells
                        .filter((c) => c.lat != null && c.lon != null)
                        .map((c) => ({
                          id: c.cell_id,
                          lat: c.lat!,
                          lon: c.lon!,
                          color: picked.has(c.cell_id) ? '#FF7900' : (AREA_COLORS[c.area_type ?? ''] ?? '#888'),
                          muted: !picked.has(c.cell_id),
                          selected: picked.has(c.cell_id),
                          tooltip: `${c.cell_id} · ${label(t.area, c.area_type)}`,
                        }))}
                      onSelect={(id) => set({ picked: picked.has(id) ? s.picked.filter((x) => x !== id) : [...s.picked, id] })}
                    />
                  </div>
                )}
                {s.cellsMode === 'list' && (
                  <textarea
                    className="min-h-24 w-full rounded-md border border-input bg-card px-3 py-2 font-mono text-sm shadow-xs focus:outline-none focus:ring-2 focus:ring-ring"
                    placeholder={t.wizard.listPlaceholder}
                    value={s.listText}
                    onChange={(e) => set({ listText: e.target.value })}
                  />
                )}
                <Field label={t.wizard.nCells} hint={t.wizard.nCellsHint} className="max-w-60">
                  <Input type="number" min={1} value={s.nCells} onChange={(e) => set({ nCells: e.target.value, presetKind: 'custom' })} />
                </Field>
              </>
            )}

            {step === 'timing' && (
              <>
                <Section title={`${t.wizard.freq} · ${t.wizard.horizon}`}>
                  <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                    <Field label={t.wizard.freq}>
                      <Select
                        value={s.freq}
                        onValueChange={(v) => setFreq(v as Freq)}
                        options={(['15min', 'h', 'D'] as Freq[]).map((f) => ({ value: f, label: label(t.freq, f) }))}
                      />
                    </Field>
                    <Field label={t.wizard.horizon} hint={stepsToHuman(s.horizon, s.freq)}>
                      <Input type="number" min={1} value={s.horizon} onChange={(e) => set({ horizon: Number(e.target.value), presetKind: 'custom' })} />
                    </Field>
                    <Field label={t.wizard.step} hint={stepsToHuman(s.step, s.freq)}>
                      <Input type="number" min={1} value={s.step} onChange={(e) => set({ step: Number(e.target.value), presetKind: 'custom' })} />
                    </Field>
                    <Field label={t.wizard.refit} hint={stepsToHuman(s.refit, s.freq)}>
                      <Input type="number" min={1} value={s.refit} onChange={(e) => set({ refit: Number(e.target.value), presetKind: 'custom' })} />
                    </Field>
                  </div>
                </Section>
                <Section title={t.wizard.evalWindow} description={t.wizard.defaultsNote}>
                  <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
                    <Field label={t.wizard.trainStart}>
                      <Input type="date" value={s.trainStart} onChange={(e) => set({ trainStart: e.target.value })} />
                    </Field>
                    <Field label={`${t.wizard.validationWindow} (${t.data.from})`}>
                      <Input type="date" value={s.valStart} onChange={(e) => set({ valStart: e.target.value })} />
                    </Field>
                    <Field label={`${t.wizard.validationWindow} (${t.data.to})`}>
                      <Input type="date" value={s.valEnd} onChange={(e) => set({ valEnd: e.target.value })} />
                    </Field>
                    <Field label={`${t.wizard.evalWindow} (${t.data.from})`}>
                      <Input type="date" value={s.evalStart} max={s.finalEval ? undefined : '2026-09-30'} onChange={(e) => set({ evalStart: e.target.value, presetKind: 'custom' })} />
                    </Field>
                    <Field label={`${t.wizard.evalWindow} (${t.data.to})`}>
                      <Input type="date" value={s.evalEnd} max={s.finalEval ? undefined : '2026-09-30'} onChange={(e) => set({ evalEnd: e.target.value, presetKind: 'custom' })} />
                    </Field>
                  </div>
                  <p className="text-sm">
                    <Badge variant="soft">{fmt(t.wizard.origins, { n: info.origins, r: info.refits })}</Badge>
                  </p>
                  <Checkbox checked={s.finalEval} onCheckedChange={setFinal} label={t.wizard.finalEval} />
                  {s.finalEval ? <Alert variant="warning" title={t.wizard.finalEvalWarning} /> : <p className="text-xs text-muted-foreground">{t.wizard.octoberLocked}</p>}
                </Section>
              </>
            )}

            {step === 'models' && (
              <>
                {models.isLoading && <Loading />}
                {models.error && <ErrorState error={models.error} onRetry={() => models.refetch()} />}
                <p className="text-xs text-muted-foreground">{t.wizard.baselineAlways}</p>
                <div className="grid gap-4 xl:grid-cols-2">
                  {grouped.map(([fam, ms]) => {
                    const avail = ms.filter((m) => m.available)
                    const allOn = avail.every((m) => s.models.includes(m.name))
                    return (
                      <div key={fam} className="flex flex-col gap-2 rounded-lg border border-border p-3">
                        <div className="flex items-center justify-between">
                          <div>
                            <h4 className="text-sm font-semibold">{label(t.family, fam)}</h4>
                            <p className="text-xs text-muted-foreground">{label(t.ux.familyDesc, fam)}</p>
                          </div>
                          {fam !== 'baseline' && avail.length > 1 && (
                            <Checkbox
                              label={t.wizard.selectFamily}
                              checked={allOn}
                              onCheckedChange={(on) =>
                                set({ models: on ? Array.from(new Set([...s.models, ...avail.map((m) => m.name)])) : s.models.filter((x) => !avail.some((m) => m.name === x)) })
                              }
                            />
                          )}
                        </div>
                        {ms.map((m) => (
                          <div key={m.name} className="flex flex-wrap items-start justify-between gap-2">
                            <Checkbox
                              checked={fam === 'baseline' ? true : s.models.includes(m.name)}
                              disabled={!m.available || fam === 'baseline'}
                              onCheckedChange={(on) => set({ models: toggle(s.models, m.name, on) })}
                              label={
                                <span>
                                  {m.label} <span className="text-xs text-muted-foreground">({m.name})</span>
                                </span>
                              }
                              description={!m.available ? `${t.wizard.unavailable}: ${m.unavailable_reason ?? ''}` : (t.ux.modelDesc[m.name] ?? m.library)}
                            />
                            <span className="flex items-center gap-1.5">
                              {s.models.includes(m.name) && (perModel[m.name] || perModel[`${m.name}+cov`]) && (
                                <Tooltip content={t.ux.estimateModelHint}>
                                  <Badge variant="outline" className="tabular">
                                    <Clock aria-hidden /> {perModel[m.name] ?? perModel[`${m.name}+cov`]}
                                  </Badge>
                                </Tooltip>
                              )}
                              <CapabilityChips m={m} />
                            </span>
                          </div>
                        ))}
                      </div>
                    )
                  })}
                </div>
              </>
            )}

            {step === 'preset' && (
              <>
                <div className="grid gap-2 md:grid-cols-3">
                  <ChoiceCard active={s.presetKind === 'quick'} onClick={() => applyPreset('quick')} title={t.wizard.presetQuick} desc={t.wizard.presetQuickDesc} />
                  <ChoiceCard active={s.presetKind === 'standard'} onClick={() => applyPreset('standard')} title={t.wizard.presetStandard} desc={t.wizard.presetStandardDesc} />
                  <ChoiceCard active={s.presetKind === 'custom'} onClick={() => applyPreset('custom')} title={t.wizard.presetCustom} desc={t.wizard.presetCustomDesc} />
                </div>
                <Field label={t.wizard.paramPreset} className="max-w-60">
                  <Select
                    value={s.paramPreset}
                    onValueChange={(v) => set({ paramPreset: v as 'fast' | 'standard', presetKind: 'custom' })}
                    options={[
                      { value: 'fast', label: t.wizard.fast },
                      { value: 'standard', label: t.wizard.standard },
                    ]}
                  />
                </Field>
                <Section title={t.wizard.trainWindows}>
                  <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-6">
                    {TRAIN_WINDOW_KEYS.map((k) => (
                      <Field key={k} label={k === 'prophet' ? 'Prophet' : label(t.family, k)}>
                        <Input type="number" min={1} value={s.trainWindows[k] ?? ''} placeholder="∞" onChange={(e) => set({ trainWindows: { ...s.trainWindows, [k]: e.target.value } })} />
                      </Field>
                    ))}
                    <Field label={`${label(t.family, 'foundation')}: context`}>
                      <Input type="number" min={16} value={s.foundationContext} onChange={(e) => set({ foundationContext: Number(e.target.value) })} />
                    </Field>
                  </div>
                </Section>
              </>
            )}

            {step === 'covariates' && (
              <>
                <Switch checked={s.covUse} onCheckedChange={(v) => set({ covUse: v })} label={<span className="font-medium">{t.wizard.useCov}</span>} />
                <p className="-mt-3 text-xs text-muted-foreground">{t.wizard.useCovHint}</p>
                {s.covUse && (
                  <>
                    <Checkbox checked={s.covStudy} onCheckedChange={(v) => set({ covStudy: v })} label={t.wizard.study} description={t.wizard.studyHint} />
                    <Section title={t.wizard.knownFuture}>
                      <CheckList options={KNOWN_FUTURE} value={s.knownFuture} onChange={(v) => set({ knownFuture: v })} available={dataset?.categorical_columns} />
                    </Section>
                    <Section title={t.wizard.forecastable}>
                      <CheckList options={FORECASTABLE} value={s.forecastable} onChange={(v) => set({ forecastable: v })} available={dataset?.numeric_columns} />
                    </Section>
                    <Section title={t.wizard.pastOnly}>
                      <CheckList
                        options={PAST_ONLY.filter((c) => c !== s.target)}
                        value={s.pastOnly}
                        onChange={(v) => set({ pastOnly: v })}
                        available={dataset?.numeric_columns}
                      />
                      <Field label={t.wizard.lags} hint={t.wizard.lagsHint} className="max-w-80">
                        <Input value={s.lagsText} placeholder={`${s.horizon}, ${s.horizon * 7}`} onChange={(e) => set({ lagsText: e.target.value })} />
                      </Field>
                    </Section>
                    <Section title={t.wizard.static}>
                      <CheckList options={STATIC} value={s.static} onChange={(v) => set({ static: v })} />
                    </Section>
                  </>
                )}
              </>
            )}

            {step === 'missing' && (
              <>
                <div className="grid gap-2 md:grid-cols-3">
                  {(['none', 'linear', 'seasonal'] as const).map((m) => (
                    <ChoiceCard
                      key={m}
                      active={s.missing === m}
                      onClick={() => set({ missing: m })}
                      title={m}
                      desc={{ none: t.wizard.missingNone, linear: t.wizard.missingLinear, seasonal: t.wizard.missingSeasonal }[m]}
                    />
                  ))}
                </div>
                <p className="text-xs text-muted-foreground">{t.wizard.missingNote}</p>
              </>
            )}

            {step === 'summary' && (
              <Summary s={s} cfg={cfg} nCellsAll={cells.length} nVariants={nVariants} info={info} est={est} errors={errors} models={models.data ?? []} />
            )}

            {errors[step] && step !== 'summary' && <Alert variant="warning" title={errors[step]} />}
            {create.error && <Alert variant="destructive" title={t.common.error}>{errorMessage(create.error)}</Alert>}

            <div className="flex items-center justify-between border-t border-border pt-4">
              <Button variant="outline" disabled={stepIdx === 0} onClick={() => setStepIdx((i) => i - 1)}>
                <ChevronLeft /> {t.common.back}
              </Button>
              {step !== 'summary' ? (
                <Button onClick={() => setStepIdx((i) => i + 1)}>
                  {t.common.next} <ChevronRight />
                </Button>
              ) : (
                <Button disabled={!!Object.keys(errors).length || create.isPending} onClick={submit}>
                  <Play /> {create.isPending ? t.wizard.submitting : t.wizard.run}
                </Button>
              )}
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  )
}

function Summary({
  s,
  cfg,
  nCellsAll,
  nVariants,
  info,
  est,
  errors,
  models,
}: {
  s: EffState
  cfg: ExperimentConfig
  nCellsAll: number
  nVariants: number
  info: { origins: number; refits: number }
  est: ReturnType<typeof useEstimate>
  errors: Partial<Record<StepKey, string>>
  models: ModelInfo[]
}) {
  const cellsText =
    s.cellsMode === 'all'
      ? `${t.wizard.cellsAll} (${nCellsAll})`
      : s.cellsMode === 'area'
        ? s.areaTypes.map((a) => label(t.area, a)).join(', ')
        : fmt(t.wizard.selectedCells, { n: cfg.cells?.length ?? 0 })
  const rows: [string, ReactNode][] = [
    [t.common.dataset, `${cfg.dataset_id} · ${t.common.target}: ${cfg.target}`],
    [t.wizard.steps.cells, `${cellsText}${cfg.n_cells ? ` → ${cfg.n_cells}` : ''}`],
    [t.wizard.freq, `${label(t.freq, s.freq)} · H = ${s.horizon} (${stepsToHuman(s.horizon, s.freq)}) · step ${stepsToHuman(s.step, s.freq)} · refit ${stepsToHuman(s.refit, s.freq)}`],
    [t.wizard.evalWindow, `${s.evalStart} → ${s.evalEnd} · ${fmt(t.wizard.origins, { n: info.origins, r: info.refits })}${s.finalEval ? ' · FINAL' : ''}`],
    [t.wizard.validationWindow, `${s.valStart} → ${s.valEnd}`],
    [t.common.models, models.filter((m) => s.models.includes(m.name)).map((m) => m.label).join(', ') + ` · ${fmt(t.wizard.willRun, { n: nVariants })}`],
    [t.wizard.paramPreset, s.paramPreset],
    [t.wizard.steps.covariates, s.covUse ? `${t.wizard.useCov}${s.covStudy ? ` + ${t.wizard.study}` : ''}` : t.common.no],
    [t.wizard.steps.missing, s.missing],
  ]
  const errs = Object.entries(errors)
  return (
    <div className="flex flex-col gap-4">
      {errs.length > 0 && (
        <Alert variant="warning" title={t.common.error}>
          <ul className="list-disc pl-4">
            {errs.map(([k, v]) => (
              <li key={k}>
                {t.wizard.steps[k]}: {v}
              </li>
            ))}
          </ul>
        </Alert>
      )}
      <Table>
        <TableBody>
          {rows.map(([k, v]) => (
            <TableRow key={k}>
              <TableCell className="w-48 text-muted-foreground">{k}</TableCell>
              <TableCell>{v}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      <Card className="bg-muted/30">
        <CardHeader>
          <CardTitle className="text-sm">{t.wizard.estimate}</CardTitle>
          {est.data && <CardDescription>{est.data.calibrated ? t.wizard.calibrated : t.wizard.uncalibrated}</CardDescription>}
        </CardHeader>
        <CardContent>
          {est.isLoading ? (
            <Loading label={t.wizard.estimating} className="py-2" />
          ) : est.error ? (
            <Alert variant="warning" title={fmt(t.wizard.estimateFailed, { msg: errorMessage(est.error) })} />
          ) : est.data ? (
            <div className="flex flex-col gap-2">
              <div className="text-2xl font-semibold text-primary">{est.data.total_human}</div>
              <div className="text-xs text-muted-foreground">
                {est.data.n_cells} {t.common.cells} · {est.data.n_origins} origins · {est.data.n_refits} refits
              </div>
              <div className="flex flex-wrap gap-1.5">
                {est.data.per_model.map((r) => (
                  <Tooltip key={r.variant} content={r.calibrated ? t.wizard.calibrated : t.wizard.uncalibrated}>
                    <Badge variant={r.calibrated ? 'outline' : 'muted'}>
                      {r.variant}: {r.human}
                    </Badge>
                  </Tooltip>
                ))}
              </div>
              {est.data.note && <p className="text-xs text-muted-foreground">{est.data.note}</p>}
            </div>
          ) : (
            <Empty className="py-3">—</Empty>
          )}
        </CardContent>
      </Card>
      <details className="text-xs">
        <summary className="cursor-pointer text-muted-foreground">{t.wizard.configJson}</summary>
        <pre className="mt-2 max-h-72 overflow-auto rounded-md bg-muted p-3">{JSON.stringify(cfg, null, 2)}</pre>
      </details>
    </div>
  )
}
