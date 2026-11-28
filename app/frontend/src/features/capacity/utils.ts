import { fmt, t } from '@/i18n'
import { fmtNum } from '@/lib/format'
import type { CapStatus } from './api'

/** "3.5 mo", "now" for 0, "> 24 mo" for null (not within the horizon). */
export function fmtMonths(m: number | null | undefined, horizon: number): string {
  if (m == null || !Number.isFinite(m)) return fmt(t.capacity.never, { n: horizon })
  if (m <= 0) return t.capacity.now
  return fmt(t.capacity.monthsShort, { n: fmtNum(m, m < 10 ? 1 : 0) })
}

export const pctTxt = (v: number | null | undefined, digits = 1) => (v == null || !Number.isFinite(v) ? '—' : `${fmtNum(v * 100, digits)} %`)

export const STATUS_VARIANT: Record<CapStatus, 'destructive' | 'warning' | 'info' | 'muted' | 'success'> = {
  over: 'destructive',
  risk6: 'destructive',
  risk12: 'warning',
  risk_h: 'info',
  ok: 'success',
}

/** Colour by months to exhaustion: red (now / soon) -> orange -> yellow -> green (beyond the horizon). */
export function monthsColor(m: number | null | undefined, horizon: number): string {
  if (m == null || !Number.isFinite(m)) return '#1A8F4C'
  if (m <= 0) return '#D92D20'
  if (m <= 6) return '#E8590C'
  if (m <= 12) return '#FF9F1A'
  if (m <= horizon) return '#E7C421'
  return '#1A8F4C'
}
