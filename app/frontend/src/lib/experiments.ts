import type { Experiment } from '@/api/types'

export function beatsCount(e: Experiment): number | null {
  const b = e.summary?.beats_baseline
  if (Array.isArray(b)) return b.length
  if (typeof b === 'number') return b
  return null
}

export function experimentLink(e: Experiment): string {
  return e.status === 'queued' || e.status === 'running' ? `/experiments/${e.id}/run` : `/experiments/${e.id}`
}
