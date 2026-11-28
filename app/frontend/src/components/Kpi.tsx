import { useMemo, type ReactNode } from 'react'
import { ArrowDownRight, ArrowUpRight, Info, Minus } from 'lucide-react'
import type { EChartsOption } from 'echarts'
import { Chart } from '@/components/Chart'
import { Card } from '@/components/ui/card'
import { Tooltip } from '@/components/ui/misc'
import { cn } from '@/lib/utils'

/** Tiny axis-less line chart for a KPI tile. */
export function Sparkline({ data, color = '#FF7900', height = 36 }: { data: (number | null)[]; color?: string; height?: number }) {
  const option = useMemo<EChartsOption>(
    () => ({
      grid: { left: 2, right: 2, top: 3, bottom: 3 },
      tooltip: { show: false },
      xAxis: { type: 'category', show: false, data: data.map((_, i) => i), boundaryGap: false },
      yAxis: { type: 'value', show: false, scale: true },
      series: [
        {
          type: 'line',
          data,
          showSymbol: false,
          smooth: true,
          silent: true,
          lineStyle: { width: 1.6, color },
          areaStyle: { color, opacity: 0.12 },
        },
      ],
    }),
    [data, color],
  )
  return <Chart option={option} height={height} />
}

/**
 * Relative or absolute change vs the previous period.
 * `goodWhen`: which direction is good ('up', 'down', or 'neutral' for no colouring).
 */
export function Delta({
  value,
  kind = 'pct',
  goodWhen = 'up',
  suffix,
  className,
}: {
  value: number | null | undefined
  kind?: 'pct' | 'abs'
  goodWhen?: 'up' | 'down' | 'neutral'
  suffix?: string
  className?: string
}) {
  if (value == null || !Number.isFinite(value)) return <span className={cn('text-xs text-muted-foreground', className)}>—</span>
  const flat = kind === 'pct' ? Math.abs(value) < 0.0005 : value === 0
  const up = value > 0
  const good = goodWhen === 'neutral' || flat ? null : (goodWhen === 'up') === up
  const Icon = flat ? Minus : up ? ArrowUpRight : ArrowDownRight
  const txt = kind === 'pct' ? `${up ? '+' : ''}${(value * 100).toFixed(1)} %` : `${up ? '+' : ''}${Math.round(value)}`
  return (
    <span
      className={cn(
        'tabular inline-flex items-center gap-0.5 text-xs font-medium',
        good === null ? 'text-muted-foreground' : good ? 'text-success' : 'text-destructive',
        className,
      )}
    >
      <Icon className="size-3.5" aria-hidden />
      {txt}
      {suffix && <span className="ml-1 font-normal text-muted-foreground">{suffix}</span>}
    </span>
  )
}

export interface KpiProps {
  label: string
  value: string
  unit?: string
  /** relative (fraction) or absolute change vs the previous period */
  delta?: number | null
  deltaKind?: 'pct' | 'abs'
  deltaGoodWhen?: 'up' | 'down' | 'neutral'
  deltaLabel?: string
  spark?: (number | null)[]
  sparkColor?: string
  help?: ReactNode
  sub?: ReactNode
  className?: string
}

/** Reusable KPI tile: label, big value + unit, delta vs previous period, optional sparkline, help tooltip. */
export function Kpi({ label, value, unit, delta, deltaKind, deltaGoodWhen, deltaLabel, spark, sparkColor, help, sub, className }: KpiProps) {
  return (
    <Card className={cn('flex min-w-0 flex-col gap-1 p-3.5', className)}>
      <div className="flex items-center justify-between gap-2">
        <span className="truncate text-xs font-medium uppercase tracking-wide text-muted-foreground">{label}</span>
        {help && (
          <Tooltip content={help} side="bottom">
            <Info className="size-3.5 text-muted-foreground" aria-label="info" />
          </Tooltip>
        )}
      </div>
      <div className="flex items-baseline gap-1.5">
        <span className="tabular text-2xl font-semibold leading-tight">{value}</span>
        {unit && <span className="text-sm text-muted-foreground">{unit}</span>}
      </div>
      <div className="flex items-center gap-2 text-xs">
        {delta !== undefined && <Delta value={delta} kind={deltaKind} goodWhen={deltaGoodWhen} suffix={deltaLabel} />}
        {sub && <span className="truncate text-muted-foreground">{sub}</span>}
      </div>
      {spark && spark.some((v) => v != null) && <Sparkline data={spark} color={sparkColor} />}
    </Card>
  )
}
