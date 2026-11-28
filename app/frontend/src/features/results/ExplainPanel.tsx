import { useMemo, useState } from 'react'
import { Sparkles } from 'lucide-react'
import { useComputeExplain, useExplain } from '@/api/hooks'
import type { ExplainModel, ExplainResponse } from '@/api/types'
import { Chart } from '@/components/Chart'
import { ChartSkeleton, ErrorState } from '@/components/States'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader } from '@/components/ui/card'
import { Field } from '@/components/ui/input'
import { Alert } from '@/components/ui/misc'
import { Select } from '@/components/ui/select'
import { useTheme } from '@/hooks/useTheme'
import { fmt, t } from '@/i18n'
import { fmtSeconds, fmtTs } from '@/lib/format'
import { toast } from '@/lib/toast'
import { ChartCard, Toggle } from './DiagnosticPanels'
import { dependenceOption, groupByHourOption, groupSharesOption, topFeaturesOption, type ImportanceKind } from './explainCharts'
import { groupColor } from './palette'

const x = () => t.resultsX.xai

/** Pick the default model: the best-ranked explained variant, preferring "+cov" (it has every group). */
function defaultModel(models: ExplainModel[], order: string[]): string | undefined {
  const names = models.map((m) => m.model)
  const ranked = order.filter((m) => names.includes(m))
  return ranked.find((m) => m.endsWith('+cov')) ?? ranked[0] ?? names[0]
}

function ComputeAlert({ id, data, variant }: { id: string; data: ExplainResponse; variant: 'none' | 'some' }) {
  const compute = useComputeExplain(id)
  const run = () =>
    compute.mutate(undefined, {
      onSuccess: (r) => toast.success(fmt(x().computed, { n: Object.keys(r.computed ?? {}).length })),
      onError: (e) => toast.error(`${x().computeFailed}: ${e instanceof Error ? e.message : String(e)}`),
    })
  const button = (
    <Button size="sm" onClick={run} disabled={compute.isPending} className="mt-1 self-start">
      <Sparkles /> {compute.isPending ? x().computing : x().compute}
    </Button>
  )
  if (variant === 'none')
    return (
      <Alert variant="info" title={x().noneTitle}>
        <span>{x().noneBody}</span>
        {data.can_compute && button}
      </Alert>
    )
  return (
    <Alert variant="info">
      <span>{fmt(x().missingSome, { models: data.missing.join(', ') })}</span>
      {button}
    </Alert>
  )
}

function OtherModelsNote({ data }: { data: ExplainResponse }) {
  if (!data.not_tree.length) return null
  return (
    <p className="text-xs text-muted-foreground">
      {fmt(x().otherModels, { models: data.not_tree.map((m) => m.model).join(', ') })} {x().otherModelsWhy}
    </p>
  )
}

export function ExplainPanel({ id, order }: { id: string; order: string[] }) {
  const { dark } = useTheme()
  const [model, setModel] = useState<string | undefined>()
  const [kind, setKind] = useState<ImportanceKind>('shap')
  const [feature, setFeature] = useState<string | undefined>()
  const [hourMode, setHourMode] = useState<'abs' | 'signed'>('abs')
  const q = useExplain(id, feature)
  const data = q.data

  const models = useMemo(() => {
    const ms = data?.models ?? []
    return [...ms].sort((a, b) => {
      const ia = order.indexOf(a.model)
      const ib = order.indexOf(b.model)
      return (ia < 0 ? 999 : ia) - (ib < 0 ? 999 : ib)
    })
  }, [data, order])
  const groupOrder = useMemo(() => models.map((m) => m.model).sort((a, b) => a.localeCompare(b)), [models])
  const active = models.find((m) => m.model === model) ?? models.find((m) => m.model === defaultModel(models, order))
  const hasShap = !!active && active.n_rows > 0
  const effKind: ImportanceKind = hasShap ? kind : 'gain'
  const feat = feature && active?.dependence[feature] ? feature : active?.features[0]?.feature
  const dep = feat ? active?.dependence[feat] : undefined
  const groups = useMemo(() => data?.groups ?? [], [data])

  const topOpt = useMemo(() => (active ? topFeaturesOption(active.features, effKind) : null), [active, effKind])
  const shareOpt = useMemo(
    () => (models.length ? groupSharesOption(groupOrder.map((n) => models.find((m) => m.model === n)!), groups, effKind) : null),
    [models, groupOrder, groups, effKind],
  )
  const depOpt = useMemo(() => (dep ? dependenceOption(dep, dark) : null), [dep, dark])
  const hourOpt = useMemo(() => (active?.by_hour ? groupByHourOption(active, groups, hourMode) : null), [active, groups, hourMode])

  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />
  if (!data)
    return (
      <div className="grid gap-4 xl:grid-cols-2">
        <ChartSkeleton height={420} />
        <ChartSkeleton height={420} />
      </div>
    )
  if (!data.available) {
    return (
      <div className="flex flex-col gap-3">
        {data.missing.length ? (
          <ComputeAlert id={id} data={data} variant="none" />
        ) : (
          <Alert variant="info" title={x().noTreeTitle}>
            {x().noTreeBody}
          </Alert>
        )}
        <OtherModelsNote data={data} />
      </div>
    )
  }
  if (!active) return null

  const kindToggle = hasShap ? (
    <Toggle
      value={effKind}
      onChange={setKind}
      options={[
        { value: 'shap', label: x().shap },
        { value: 'gain', label: x().gain },
      ]}
    />
  ) : undefined
  const featOptions = active.all_features.map((f) => ({ value: f, label: f }))

  return (
    <div className="flex flex-col gap-4">
      <Card>
        <CardHeader className="pb-3">
          <div className="flex flex-wrap items-end justify-between gap-3">
            <div className="flex flex-wrap items-end gap-3">
              <Field label={x().model} className="w-56">
                <Select
                  value={active.model}
                  onValueChange={(v) => {
                    setModel(v)
                    setFeature(undefined)
                  }}
                  options={models.map((m) => ({ value: m.model, label: m.model }))}
                />
              </Field>
              {kindToggle && (
                <div className="flex flex-col gap-1">
                  <span className="text-xs font-medium text-muted-foreground">{x().importance}</span>
                  {kindToggle}
                </div>
              )}
            </div>
            <CardDescription className="max-w-xl text-xs">
              {fmt(x().meta, {
                rows: active.n_rows.toLocaleString(),
                start: fmtTs(active.sample_start ?? null),
                end: fmtTs(active.sample_end ?? null),
                fit: fmtTs(active.fit_origin ?? null),
                fits: active.n_fits ?? 1,
                sec: fmtSeconds(active.explain_sec),
              })}{' '}
              · {active.source === 'posthoc' ? x().sourcePosthoc : x().sourceBacktest}
            </CardDescription>
          </div>
        </CardHeader>
        <CardContent className="pt-0">
          <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
            {groups
              .filter((g) => models.some((m) => m.group_shares.some((s) => s.group === g)))
              .map((g) => (
                <span key={g} className="inline-flex items-center gap-1.5">
                  <span aria-hidden className="size-2.5 rounded-sm" style={{ background: groupColor(g) }} />
                  {x().groups[g] ?? g}
                </span>
              ))}
          </div>
        </CardContent>
      </Card>

      {data.missing.length > 0 && <ComputeAlert id={id} data={data} variant="some" />}

      <div className="grid gap-4 xl:grid-cols-2">
        <ChartCard
          title={fmt(x().topTitle, { n: active.features.length, model: active.model })}
          hint={effKind === 'gain' ? fmt(x().topHintGain, { n: active.n_fits ?? 1 }) : fmt(x().topHintShap, { n: active.n_rows.toLocaleString() })}
        >
          {topOpt && <Chart option={topOpt} height={Math.max(280, active.features.length * 22 + 50)} />}
        </ChartCard>
        <ChartCard title={x().groupsTitle} hint={x().groupsHint} action={kindToggle}>
          {shareOpt && <Chart option={shareOpt} height={Math.max(220, models.length * 48 + 90)} />}
        </ChartCard>

        {hasShap && (
          <ChartCard
            title={x().depTitle}
            hint={dep?.kind === 'categorical' ? x().depHintCat : x().depHint}
            action={<Select className="w-64" aria-label={x().feature} value={feat ?? ''} onValueChange={setFeature} options={featOptions} />}
          >
            {depOpt ? <Chart option={depOpt} height={360} loading={q.isFetching} /> : <ChartSkeleton height={360} />}
          </ChartCard>
        )}
        {hourOpt && (
          <ChartCard
            title={x().hourTitle}
            hint={hourMode === 'abs' ? x().hourHintAbs : x().hourHintSigned}
            action={
              <Toggle
                value={hourMode}
                onChange={setHourMode}
                options={[
                  { value: 'abs', label: x().magnitude },
                  { value: 'signed', label: x().signed },
                ]}
              />
            }
          >
            <Chart option={hourOpt} height={360} />
          </ChartCard>
        )}
      </div>

      <div className="flex flex-col gap-1">
        {hasShap && <p className="text-xs text-muted-foreground">{x().unitNote}</p>}
        <OtherModelsNote data={data} />
      </div>
    </div>
  )
}
