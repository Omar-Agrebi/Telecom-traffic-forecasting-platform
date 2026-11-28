// Inline SVG diagrams. Colours come from theme tokens through Tailwind classes, so they follow light/dark.

function Box({ x, y, w, h, title, sub, tone }: { x: number; y: number; w: number; h: number; title: string; sub?: string; tone: 'real' | 'synthetic' | 'derived' | 'model' }) {
  const cls = {
    real: 'fill-success-soft stroke-success',
    synthetic: 'fill-warning-soft stroke-warning',
    derived: 'fill-card stroke-border',
    model: 'fill-primary-soft stroke-primary',
  }[tone]
  return (
    <g>
      <rect x={x} y={y} width={w} height={h} rx={8} className={cls} strokeWidth={1.5} />
      <text x={x + w / 2} y={y + h / 2 - (sub ? 5 : -4)} textAnchor="middle" className="fill-foreground text-[13px] font-semibold">
        {title}
      </text>
      {sub && (
        <text x={x + w / 2} y={y + h / 2 + 12} textAnchor="middle" className="fill-muted-foreground text-[10.5px]">
          {sub}
        </text>
      )}
    </g>
  )
}

function Arrow({ d }: { d: string }) {
  return <path d={d} fill="none" className="stroke-muted-foreground" strokeWidth={1.5} markerEnd="url(#arr)" />
}

export function PipelineDiagram() {
  return (
    <svg viewBox="0 0 900 360" role="img" aria-label="Data pipeline: real sources and synthetic usage feed the dataset, then cell_view, then the models" className="w-full min-w-[640px]">
      <defs>
        <marker id="arr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M0 0L10 5L0 10z" className="fill-muted-foreground" />
        </marker>
      </defs>
      {/* sources */}
      <text x={10} y={18} className="fill-muted-foreground text-[11px] font-medium">
        INPUTS
      </text>
      <Box x={10} y={30} w={170} h={50} title="Cell positions & bands" sub="synthetic fallback, not scraped" tone="synthetic" />
      <Box x={10} y={95} w={170} h={50} title="nPerf coverage / speed" sub="placeholders by area type" tone="synthetic" />
      <Box x={10} y={160} w={170} h={50} title="Open-Meteo weather" sub="real, hourly" tone="real" />
      <Box x={10} y={225} w={170} h={50} title="Tunisian calendar" sub="real, config/calendar.yaml" tone="real" />
      {/* generator */}
      <Box x={250} y={60} w={190} h={110} title="Synthetic usage" sub="10,000 devices, sessions, handovers," tone="synthetic" />
      <text x={345} y={142} textAnchor="middle" className="fill-muted-foreground text-[10.5px]">
        service mix, effects, outages
      </text>
      {/* dataset */}
      <Box x={510} y={60} w={170} h={110} title="dataset" sub="device x cell x 15 min" tone="derived" />
      <text x={595} y={142} textAnchor="middle" className="fill-muted-foreground text-[10.5px]">
        27 columns, ~45 M rows
      </text>
      <Box x={510} y={225} w={170} h={50} title="cell_view" sub="cell x slot, traffic_mb" tone="derived" />
      {/* models */}
      <Box x={740} y={190} w={150} h={120} title="Models" sub="baseline, ARIMA/ETS, Prophet," tone="model" />
      <text x={815} y={277} textAnchor="middle" className="fill-muted-foreground text-[10.5px]">
        GBM, LSTM/GRU, N-BEATS,
      </text>
      <text x={815} y={292} textAnchor="middle" className="fill-muted-foreground text-[10.5px]">
        PatchTST, Chronos
      </text>
      <Arrow d="M180 55 C215 55 215 90 250 95" />
      <Arrow d="M180 120 C215 120 215 115 250 115" />
      <Arrow d="M180 185 C215 185 215 140 250 135" />
      <Arrow d="M180 250 C225 250 225 160 250 155" />
      <Arrow d="M440 115 L510 115" />
      <Arrow d="M595 170 L595 225" />
      <Arrow d="M680 250 L740 250" />
      <Arrow d="M180 185 C400 330 600 330 740 285" />
      {/* legend */}
      <g transform="translate(250 320)">
        {(
          [
            ['fill-success-soft stroke-success', 'real / public'],
            ['fill-warning-soft stroke-warning', 'synthetic or placeholder'],
            ['fill-primary-soft stroke-primary', 'models'],
          ] as const
        ).map(([c, l], i) => (
          <g key={l} transform={`translate(${i * 150} 0)`}>
            <rect width={14} height={14} rx={3} className={c} strokeWidth={1.5} />
            <text x={20} y={11} className="fill-muted-foreground text-[11px]">
              {l}
            </text>
          </g>
        ))}
      </g>
      <text x={450} y={352} textAnchor="middle" className="fill-muted-foreground text-[10.5px]">
        Weather also feeds the models directly as covariates (curved arrow).
      </text>
    </svg>
  )
}

export function BacktestDiagram() {
  const folds = 5
  const x0 = 140
  const rowH = 34
  const unit = 38 // px per training "day" step
  return (
    <svg viewBox="0 0 900 260" role="img" aria-label="Rolling-origin backtest: each fold trains on the past and forecasts the next 24 hours; the origin moves forward one day" className="w-full min-w-[640px]">
      <defs>
        <marker id="arr2" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M0 0L10 5L0 10z" className="fill-muted-foreground" />
        </marker>
      </defs>
      {Array.from({ length: folds }, (_, i) => {
        const y = 20 + i * rowH
        const trainW = 330 + i * unit
        return (
          <g key={i}>
            <text x={10} y={y + 19} className="fill-muted-foreground text-[12px]">
              Fold {i + 1} · origin {i + 1}
            </text>
            <rect x={x0} y={y} width={trainW} height={24} rx={4} className="fill-muted stroke-border" />
            <text x={x0 + 8} y={y + 16} className="fill-muted-foreground text-[11px]">
              history (only data before the origin)
            </text>
            <rect x={x0 + trainW} y={y} width={unit - 4} height={24} rx={4} className="fill-primary" />
            <line x1={x0 + trainW} x2={x0 + trainW} y1={y - 3} y2={y + 27} className="stroke-foreground" strokeWidth={1.5} />
          </g>
        )
      })}
      <line x1={x0} x2={800} y1={210} y2={210} className="stroke-muted-foreground" strokeWidth={1.5} markerEnd="url(#arr2)" />
      <text x={800} y={228} textAnchor="end" className="fill-muted-foreground text-[11px]">
        time
      </text>
      <g transform="translate(140 236)">
        <rect width={14} height={14} rx={3} className="fill-muted stroke-border" />
        <text x={20} y={11} className="fill-muted-foreground text-[11px]">
          what the model may see
        </text>
        <rect x={190} width={14} height={14} rx={3} className="fill-primary" />
        <text x={210} y={11} className="fill-muted-foreground text-[11px]">
          next 24 h, scored against actuals
        </text>
        <line x1={420} x2={420} y1={-1} y2={15} className="stroke-foreground" strokeWidth={1.5} />
        <text x={430} y={11} className="fill-muted-foreground text-[11px]">
          origin (00:00)
        </text>
      </g>
    </svg>
  )
}
