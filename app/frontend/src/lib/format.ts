/**
 * Formatting helpers.
 *
 * Data timestamps from the API are naive Tunisia local time ("2026-09-03T14:00:00").
 * They are parsed as if they were UTC and always formatted with UTC getters (and ECharts
 * runs with useUTC: true), so the browser time zone never shifts them.
 */

const NAIVE = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2}))?)?/

export function parseTs(s: string | number | null | undefined): number {
  if (s == null) return NaN
  if (typeof s === 'number') return s
  const m = NAIVE.exec(s)
  if (!m) return NaN
  return Date.UTC(+m[1], +m[2] - 1, +m[3], +(m[4] ?? 0), +(m[5] ?? 0), +(m[6] ?? 0))
}

const pad = (n: number) => String(n).padStart(2, '0')

export function fmtDate(s: string | number | null | undefined): string {
  const t = parseTs(s)
  if (!Number.isFinite(t)) return '—'
  const d = new Date(t)
  return `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}`
}

export function fmtTs(s: string | number | null | undefined): string {
  const t = parseTs(s)
  if (!Number.isFinite(t)) return '—'
  const d = new Date(t)
  return `${fmtDate(t)} ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}`
}

/** Short form for chart axes and tooltips. */
export function fmtTsShort(t: number): string {
  const d = new Date(t)
  return `${pad(d.getUTCDate())}/${pad(d.getUTCMonth() + 1)} ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}`
}

/** "YYYY-MM-DDTHH:mm:ss" for a ms value (naive). */
export function toNaiveIso(t: number): string {
  const d = new Date(t)
  return `${fmtDate(t)}T${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}:${pad(d.getUTCSeconds())}`
}

export function addDays(date: string, days: number): string {
  return fmtDate(parseTs(date) + days * 86400000)
}

export function fmtNum(x: number | null | undefined, digits = 2): string {
  if (x == null || !Number.isFinite(x)) return '—'
  const a = Math.abs(x)
  if (a !== 0 && a < 10 ** -digits) return x.toExponential(1)
  if (a >= 1e6) return (x / 1e6).toFixed(2) + ' M'
  if (a >= 1e4) return Math.round(x).toLocaleString('en-US')
  return x.toLocaleString('en-US', { maximumFractionDigits: digits, minimumFractionDigits: 0 })
}

export function fmtInt(x: number | null | undefined): string {
  if (x == null || !Number.isFinite(x)) return '—'
  return Math.round(x).toLocaleString('en-US')
}

/** fraction (0.8) -> "80.0 %" */
export function fmtPct(x: number | null | undefined, digits = 1): string {
  if (x == null || !Number.isFinite(x)) return '—'
  return `${(x * 100).toFixed(digits)} %`
}

export function fmtSeconds(s: number | null | undefined): string {
  if (s == null || !Number.isFinite(s)) return '—'
  if (s < 1) return `${(s * 1000).toFixed(0)} ms`
  if (s < 90) return `${s.toFixed(1)} s`
  if (s < 5400) return `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`
  return `${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min`
}

export function fmtBytes(b: number | null | undefined): string {
  if (b == null || !Number.isFinite(b)) return '—'
  const u = ['B', 'KB', 'MB', 'GB', 'TB']
  let i = 0
  let v = b
  while (v >= 1024 && i < u.length - 1) {
    v /= 1024
    i++
  }
  return `${v.toFixed(i ? 1 : 0)} ${u[i]}`
}

/** Seconds per step for an experiment frequency. */
export const FREQ_SECONDS: Record<string, number> = { '15min': 900, h: 3600, D: 86400 }

export function stepsToHuman(steps: number, freq: string): string {
  const sec = steps * (FREQ_SECONDS[freq] ?? 3600)
  if (sec % 86400 === 0) return `${sec / 86400} d`
  if (sec % 3600 === 0) return `${sec / 3600} h`
  return `${sec / 60} min`
}
