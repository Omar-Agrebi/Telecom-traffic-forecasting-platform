import { label, t } from '@/i18n'

export function segmentOptions(avail: Record<string, string[]> | undefined) {
  const out = [{ value: 'all', label: t.segmentDim.all }]
  for (const [dim, vals] of Object.entries(avail ?? {})) {
    for (const v of vals) out.push({ value: `${dim}:${v}`, label: `${label(t.segmentDim, dim)}: ${label({ ...t.area, ...t.periodName, ...t.specialDay }, v)}` })
  }
  return out
}
