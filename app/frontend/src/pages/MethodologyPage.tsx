import { useSearchParams } from 'react-router-dom'
import { Printer } from 'lucide-react'
import { PageHeader } from '@/components/Layout'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { BacktestDiagram, PipelineDiagram } from '@/features/methodology/Diagrams'
import { EFFECTS, FAMILIES, GLOSSARY, IMPERFECTIONS, METRICS, PROVENANCE } from '@/features/methodology/content'
import { t } from '@/i18n'

const kindStyle = { real: 'bg-success-soft text-success', synthetic: 'bg-warning-soft text-warning', placeholder: 'bg-warning-soft text-warning' } as const

function DataTab() {
  return (
    <div className="flex flex-col gap-4">
      <Card>
        <CardHeader>
          <CardTitle>From public sources to forecasting input</CardTitle>
          <CardDescription>Real inputs set the calendar and weather; devices and usage are simulated because operator data is private.</CardDescription>
        </CardHeader>
        <CardContent className="overflow-x-auto">
          <PipelineDiagram />
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Provenance</CardTitle>
          <CardDescription>What is real and what is not. Nothing was scraped from CellMapper or nPerf.</CardDescription>
        </CardHeader>
        <CardContent>
          <ul className="flex flex-col gap-2 text-sm">
            {PROVENANCE.map((p) => (
              <li key={p.label} className="flex flex-wrap items-baseline gap-2">
                <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${kindStyle[p.kind]}`}>{p.kind}</span>
                <span className="font-medium">{p.label}</span>
                <span className="text-muted-foreground">{p.detail}</span>
              </li>
            ))}
          </ul>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Two tables</CardTitle>
        </CardHeader>
        <CardContent className="grid gap-3 text-sm text-muted-foreground md:grid-cols-2">
          <p>
            <strong className="text-foreground">dataset</strong>: one row per device on one cell in one 15-minute bucket where it used data. A session of 40 minutes gives 3-4 rows; a handover splits it across two cells with the same session_id.
          </p>
          <p>
            <strong className="text-foreground">cell_view</strong>: the aggregation the models read, one row per cell per slot over the whole period, including empty slots (0) and outages (NaN). Its total traffic equals the dataset total.
          </p>
        </CardContent>
      </Card>
    </div>
  )
}

function EffectsTab() {
  return (
    <div className="flex flex-col gap-4">
      <Card>
        <CardHeader>
          <CardTitle>Simulated effects</CardTitle>
          <CardDescription>All multiplicative and kept modest, so no model family is favoured by the simulation. They are logged in the run configuration.</CardDescription>
        </CardHeader>
        <CardContent className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="text-xs text-muted-foreground">
              <tr>
                <th className="py-1.5 pr-4 font-medium">Effect</th>
                <th className="py-1.5 pr-4 font-medium">Size</th>
                <th className="py-1.5 font-medium">Note</th>
              </tr>
            </thead>
            <tbody>
              {EFFECTS.map((e) => (
                <tr key={e.effect} className="border-t border-border align-top">
                  <td className="py-2 pr-4 font-medium">{e.effect}</td>
                  <td className="py-2 pr-4">{e.size}</td>
                  <td className="py-2 text-muted-foreground">{e.note}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Data imperfections</CardTitle>
          <CardDescription>Injected on purpose and logged as ground truth (never as dataset columns).</CardDescription>
        </CardHeader>
        <CardContent>
          <ul className="flex flex-col gap-2 text-sm">
            {IMPERFECTIONS.map((i) => (
              <li key={i.name}>
                <span className="font-medium">{i.name}</span> <Badge variant="outline">{i.rate}</Badge>
                <p className="mt-0.5 text-muted-foreground">{i.note}</p>
              </li>
            ))}
          </ul>
        </CardContent>
      </Card>
    </div>
  )
}

function ModelsTab() {
  return (
    <div className="grid gap-4 md:grid-cols-2">
      {FAMILIES.map((f) => (
        <Card key={f.key} className="break-inside-avoid">
          <CardHeader>
            <CardTitle>{f.name}</CardTitle>
            <CardDescription>{f.models}</CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-2 text-sm">
            <p>{f.plain}</p>
            <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-muted-foreground">
              <dt className="font-medium text-foreground">Inputs</dt>
              <dd>{f.inputs}</dd>
              <dt className="font-medium text-success">Strengths</dt>
              <dd>{f.strengths}</dd>
              <dt className="font-medium text-warning">Weaknesses</dt>
              <dd>{f.weaknesses}</dd>
            </dl>
          </CardContent>
        </Card>
      ))}
      <p className="text-sm text-muted-foreground md:col-span-2">
        All models share the same input contract and output format: a P10/P50/P90 forecast per cell and future step. Forecasts are clipped at 0. Models with "+cov" also receive calendar flags, events and weather (simulated forecasts with noise in backtests, the live Open-Meteo forecast in forecast mode).
      </p>
    </div>
  )
}

function EvalTab() {
  return (
    <div className="flex flex-col gap-4">
      <Card>
        <CardHeader>
          <CardTitle>Rolling-origin backtest</CardTitle>
          <CardDescription>
            Every day at 00:00 (an origin) each model sees only the past and forecasts the next 24 hours. The origin then moves forward and the process repeats; metrics are averaged over all folds. Outage slots are excluded. Models are refitted weekly.
          </CardDescription>
        </CardHeader>
        <CardContent className="overflow-x-auto">
          <BacktestDiagram />
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Metrics</CardTitle>
          <CardDescription>y = actual, ŷ = forecast. MASE against the seasonal-naive baseline is the headline number: a model is only useful if its MASE is clearly below 1.</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-3 md:grid-cols-2">
          {METRICS.map((m) => (
            <div key={m.name} className="break-inside-avoid rounded-md border border-border p-3">
              <div className="flex items-center justify-between">
                <h4 className="text-sm font-semibold">{m.name}</h4>
                <Badge variant="outline">{m.better === 'lower' ? 'lower is better' : m.better}</Badge>
              </div>
              <pre className="my-2 overflow-x-auto rounded bg-muted px-3 py-2 font-mono text-xs leading-snug">{m.formula.join('\n')}</pre>
              <p className="text-sm text-muted-foreground">{m.plain}</p>
            </div>
          ))}
        </CardContent>
      </Card>
    </div>
  )
}

function GlossaryTab() {
  return (
    <Card>
      <CardContent className="pt-4">
        <dl className="grid gap-x-6 gap-y-3 text-sm md:grid-cols-[12rem_1fr]">
          {GLOSSARY.map(([k, v]) => (
            <div key={k} className="contents">
              <dt className="font-semibold">{k}</dt>
              <dd className="text-muted-foreground">{v}</dd>
            </div>
          ))}
        </dl>
      </CardContent>
    </Card>
  )
}

export default function MethodologyPage() {
  const [params, setParams] = useSearchParams()
  const tab = params.get('tab') ?? 'data'
  const setTab = (v: string) => setParams({ tab: v }, { replace: true })
  const T = t.method.tabs
  return (
    <div>
      <PageHeader
        title={t.method.title}
        description={t.method.description}
        actions={
          <Button variant="outline" onClick={() => window.print()} className="print:hidden">
            <Printer className="size-4" aria-hidden /> {t.method.print}
          </Button>
        }
      />
      <Tabs value={tab} onValueChange={setTab}>
        <TabsList className="print:hidden">
          {(Object.keys(T) as (keyof typeof T)[]).map((k) => (
            <TabsTrigger key={k} value={k}>
              {T[k]}
            </TabsTrigger>
          ))}
        </TabsList>
        <TabsContent value="data">
          <DataTab />
        </TabsContent>
        <TabsContent value="effects">
          <EffectsTab />
        </TabsContent>
        <TabsContent value="models">
          <ModelsTab />
        </TabsContent>
        <TabsContent value="eval">
          <EvalTab />
        </TabsContent>
        <TabsContent value="glossary">
          <GlossaryTab />
        </TabsContent>
      </Tabs>
    </div>
  )
}
