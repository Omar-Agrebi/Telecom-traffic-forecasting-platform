import { clsx, type ClassValue } from 'clsx'
import { twMerge } from 'tailwind-merge'

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

export function uniq<T>(xs: T[]): T[] {
  return Array.from(new Set(xs))
}

export function quantile(sorted: number[], q: number): number {
  if (!sorted.length) return NaN
  const pos = (sorted.length - 1) * q
  const lo = Math.floor(pos)
  const hi = Math.ceil(pos)
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (pos - lo)
}

export function isNum(x: unknown): x is number {
  return typeof x === 'number' && Number.isFinite(x)
}

export type SortDir = 'asc' | 'desc'

/** Generic sort helper: nulls always last. */
export function sortRows<T>(rows: T[], key: (r: T) => unknown, dir: SortDir): T[] {
  const s = dir === 'asc' ? 1 : -1
  return [...rows].sort((a, b) => {
    const x = key(a)
    const y = key(b)
    const xn = x == null || (typeof x === 'number' && !Number.isFinite(x))
    const yn = y == null || (typeof y === 'number' && !Number.isFinite(y))
    if (xn && yn) return 0
    if (xn) return 1
    if (yn) return -1
    if (typeof x === 'number' && typeof y === 'number') return (x - y) * s
    if (typeof x === 'boolean' && typeof y === 'boolean') return (Number(x) - Number(y)) * s
    return String(x).localeCompare(String(y)) * s
  })
}
