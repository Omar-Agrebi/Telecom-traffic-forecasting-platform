import { parseTs } from './format'

export interface Run {
  start: number
  end: number
  value: string
}

/** Consecutive runs of a categorical column where the value is not the default. */
export function categoricalRuns(timestamps: number[], values: (string | number | null)[], neutral: string[]): Run[] {
  const out: Run[] = []
  const step = timestamps.length > 1 ? timestamps[1] - timestamps[0] : 3600000
  let cur: Run | null = null
  for (let i = 0; i < timestamps.length; i++) {
    const v = values[i] == null ? null : String(values[i])
    const active = v != null && !neutral.includes(v)
    const tEnd = i + 1 < timestamps.length ? timestamps[i + 1] : timestamps[i] + step
    if (active && cur && cur.value === v && Math.abs(cur.end - timestamps[i]) <= step * 1.5) {
      cur.end = tEnd
    } else {
      if (cur) out.push(cur)
      cur = active ? { start: timestamps[i], end: tEnd, value: v! } : null
    }
  }
  if (cur) out.push(cur)
  return out
}

export const OVERLAY_COLORS: Record<string, string> = {
  ramadan: 'rgba(142,68,173,0.13)',
  summer: 'rgba(231,196,33,0.16)',
  school_break: 'rgba(36,99,201,0.10)',
  holiday: 'rgba(26,143,76,0.20)',
  eid: 'rgba(14,154,167,0.24)',
  match: 'rgba(255,121,0,0.28)',
  concert: 'rgba(255,121,0,0.28)',
  festival: 'rgba(255,121,0,0.28)',
  other: 'rgba(255,121,0,0.22)',
  outage: 'rgba(92,99,112,0.30)',
}

export function markAreaData(runs: Run[], labeler: (v: string) => string) {
  return runs.map((r) => [
    { xAxis: r.start, name: labeler(r.value), itemStyle: { color: OVERLAY_COLORS[r.value] ?? 'rgba(127,127,127,0.15)' } },
    { xAxis: r.end },
  ])
}

export function rangesToRuns(rows: { start: string; end: string; kind?: string }[], kind: string): Run[] {
  return rows
    .map((r) => ({ start: parseTs(r.start), end: parseTs(r.end), value: r.kind ?? kind }))
    .filter((r) => Number.isFinite(r.start) && Number.isFinite(r.end))
}
