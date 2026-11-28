import type { EChartsOption } from 'echarts'
import type { ExplainDependence, ExplainFeature, ExplainModel } from '@/api/types'
import { t } from '@/i18n'
import { fmtNum } from '@/lib/format'
import { groupColor } from './palette'

export type ImportanceKind = 'gain' | 'shap'

const pct = (v: number) => `${(v * 100).toFixed(1)} %`
const groupName = (g: string) => t.resultsX.xai.groups[g] ?? g

/** Horizontal bars of the top features, coloured by feature group, sorted by the chosen importance. */
export function topFeaturesOption(features: ExplainFeature[], kind: ImportanceKind): EChartsOption {
  const key = kind === 'gain' ? 'gain_share' : 'shap_share'
  const rows = [...features].sort((a, b) => b[key] - a[key])
  return {
    tooltip: {
      trigger: 'item',
      formatter: (p: unknown) => {
        const r = rows[(p as { dataIndex: number }).dataIndex]
        return `<b>${r.feature}</b><br/>${groupName(r.group)}<br/>${t.resultsX.xai.gain}: ${pct(r.gain_share)}<br/>${t.resultsX.xai.shap}: ${r.shap != null ? `${fmtNum(r.shap, 4)} (${pct(r.shap_share)})` : '—'}`
      },
    },
    grid: { left: 8, right: 56, top: 8, bottom: 32, containLabel: true },
    yAxis: { type: 'category', data: rows.map((r) => r.feature), inverse: true, axisLabel: { width: 200, overflow: 'truncate' } },
    xAxis: { type: 'value', name: `${kind === 'gain' ? t.resultsX.xai.gain : t.resultsX.xai.shap} (${t.resultsX.xai.share})`, nameLocation: 'middle', nameGap: 22, axisLabel: { formatter: (v: number) => `${Math.round(v * 100)} %` } },
    series: [
      {
        type: 'bar',
        data: rows.map((r) => ({ value: r[key], itemStyle: { color: groupColor(r.group), borderRadius: [0, 3, 3, 0] } })),
        label: { show: true, position: 'right', fontSize: 10, formatter: (p) => pct(Number(p.value)) },
      },
    ],
  }
}

/** 100 % stacked bar per model: share of the importance per feature group. */
export function groupSharesOption(models: ExplainModel[], groups: string[], kind: ImportanceKind): EChartsOption {
  const key = kind === 'gain' ? 'gain_share' : 'shap_share'
  const used = groups.filter((g) => models.some((m) => m.group_shares.some((s) => s.group === g && s[key] > 0)))
  return {
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, valueFormatter: (v) => pct(Number(v)) },
    legend: { bottom: 0, type: 'scroll' },
    grid: { left: 8, right: 24, top: 8, bottom: 56, containLabel: true },
    yAxis: { type: 'category', data: models.map((m) => m.model), inverse: true },
    xAxis: { type: 'value', max: 1, axisLabel: { formatter: (v: number) => `${Math.round(v * 100)} %` } },
    series: used.map((g) => ({
      name: groupName(g),
      type: 'bar' as const,
      stack: 'share',
      itemStyle: { color: groupColor(g) },
      emphasis: { focus: 'series' as const },
      label: { show: true, formatter: (p: { value: unknown }) => (Number(p.value) >= 0.08 ? `${Math.round(Number(p.value) * 100)}%` : ''), fontSize: 10, color: '#fff' },
      data: models.map((m) => m.group_shares.find((s) => s.group === g)?.[key] ?? 0),
    })),
  }
}

// small deterministic jitter so categorical dots do not sit on one line
function jitter(i: number): number {
  const x = Math.sin(i * 12.9898) * 43758.5453
  return (x - Math.floor(x) - 0.5) * 0.6
}

/** SHAP dependence: feature value vs its contribution; numeric = scatter coloured by hour, categorical = jittered strip. */
export function dependenceOption(d: ExplainDependence, dark: boolean): EChartsOption {
  const hasHour = !!d.hour && d.hour.length === d.shap.length && new Set(d.hour).size > 1
  const visualMap = hasHour
    ? {
        type: 'continuous' as const,
        min: 0,
        max: 23,
        dimension: 2,
        orient: 'horizontal' as const,
        right: 8,
        top: 0,
        itemHeight: 120,
        itemWidth: 10,
        text: ['23h', '0h'],
        calculable: false,
        inRange: { color: dark ? ['#4f7fd6', '#e6e6ea', '#ff8a1f'] : ['#2463c9', '#c9c9cf', '#ff7900'] },
        textStyle: { fontSize: 10 },
      }
    : undefined
  const tip = (p: unknown) => {
    const v = (p as { value: (number | string)[] }).value
    const xLabel = d.kind === 'categorical' ? d.categories?.[Math.round(Number(v[0]))] : fmtNum(Number(v[0]), 3)
    return `${d.feature} = <b>${xLabel}</b><br/>${t.resultsX.xai.contribution}: ${fmtNum(Number(v[1]), 4)}${hasHour ? `<br/>${String(v[2]).padStart(2, '0')}:00` : ''}`
  }
  const zero = { symbol: 'none', silent: true, lineStyle: { type: 'dashed' as const, color: '#8B9099' }, label: { show: false }, data: [{ yAxis: 0 }] }
  if (d.kind === 'categorical') {
    const cats = d.categories ?? []
    const ix = new Map(cats.map((c, i) => [c, i]))
    return {
      tooltip: { trigger: 'item', formatter: tip },
      grid: { left: 8, right: 16, top: hasHour ? 36 : 16, bottom: 40, containLabel: true },
      visualMap,
      xAxis: { type: 'value', min: -0.5, max: cats.length - 0.5, interval: 1, name: d.feature, nameLocation: 'middle', nameGap: 26, axisLabel: { formatter: (v: number) => cats[Math.round(v)] ?? '' }, splitLine: { show: false } },
      yAxis: { type: 'value', name: t.resultsX.xai.contribution, scale: true },
      series: [
        {
          type: 'scatter',
          symbolSize: 5,
          itemStyle: { color: groupColor(d.group), opacity: 0.55 },
          data: d.x.map((x, i) => [(ix.get(String(x)) ?? 0) + jitter(i), d.shap[i], d.hour?.[i] ?? 0]),
          markLine: zero,
        },
      ],
    }
  }
  return {
    tooltip: { trigger: 'item', formatter: tip },
    grid: { left: 8, right: 16, top: hasHour ? 36 : 16, bottom: 40, containLabel: true },
    visualMap,
    xAxis: { type: 'value', name: `${d.feature} (${t.resultsX.xai.featureValue})`, nameLocation: 'middle', nameGap: 26, scale: true },
    yAxis: { type: 'value', name: t.resultsX.xai.contribution, scale: true },
    series: [
      {
        type: 'scatter',
        symbolSize: 5,
        large: d.x.length > 1500,
        itemStyle: { color: groupColor(d.group), opacity: 0.6 },
        data: d.x.map((x, i) => [x as number, d.shap[i], d.hour?.[i] ?? 0]),
        markLine: zero,
      },
    ],
  }
}

/** Contribution of each feature group by hour: stacked area of mean |SHAP|, or stacked bars of mean signed SHAP. */
export function groupByHourOption(m: ExplainModel, groups: string[], mode: 'abs' | 'signed'): EChartsOption {
  const bh = m.by_hour!
  const src = mode === 'abs' ? bh.mean_abs : bh.mean
  const used = groups.filter((g) => src[g])
  return {
    tooltip: { trigger: 'axis', valueFormatter: (v) => fmtNum(Number(v), 4) },
    legend: { bottom: 0, type: 'scroll' },
    grid: { left: 8, right: 16, top: 16, bottom: 56, containLabel: true },
    xAxis: { type: 'category', data: bh.hours.map((h) => `${String(h).padStart(2, '0')}h`), boundaryGap: mode !== 'abs', name: t.resultsX.xai.hourOfDay, nameLocation: 'middle', nameGap: 26 },
    yAxis: { type: 'value', name: t.resultsX.xai.unitAxis },
    series: used.map((g) =>
      mode === 'abs'
        ? {
            name: groupName(g),
            type: 'line' as const,
            stack: 'g',
            symbol: 'none',
            smooth: 0.2,
            areaStyle: { opacity: 0.75 },
            lineStyle: { width: 0.5 },
            itemStyle: { color: groupColor(g) },
            emphasis: { focus: 'series' as const },
            data: src[g],
          }
        : {
            name: groupName(g),
            type: 'bar' as const,
            stack: 'g',
            itemStyle: { color: groupColor(g) },
            emphasis: { focus: 'series' as const },
            data: src[g],
          },
    ),
  }
}
