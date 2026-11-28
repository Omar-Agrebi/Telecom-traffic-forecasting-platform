/** Categorical palette: orange accent first, then distinguishable hues. */
export const PALETTE = ['#FF7900', '#2463C9', '#1A8F4C', '#8E44AD', '#D92D20', '#0E9AA7', '#B25E00', '#5C6370', '#C2185B', '#7CB342']

export const AREA_COLORS: Record<string, string> = {
  urban: '#FF7900',
  suburban: '#2463C9',
  rural: '#1A8F4C',
  campus: '#8E44AD',
}

export const BASELINE_COLOR = '#5C6370'

/** Above this many points per series, line series switch to LTTB sampling and large mode. */
export const LARGE_THRESHOLD = 5000

export function lineDefaults(n: number) {
  return n > LARGE_THRESHOLD ? { sampling: 'lttb' as const, large: true, largeThreshold: LARGE_THRESHOLD } : {}
}

/** Sequential load scale (0 -> 1+): green, yellow, orange, red. */
export function loadColor(v: number | null | undefined, max = 1): string {
  if (v == null || !Number.isFinite(v)) return '#9d9da6'
  const x = Math.max(0, Math.min(1, v / max))
  const stops = [
    [0, [26, 143, 76]],
    [0.4, [231, 196, 33]],
    [0.7, [255, 121, 0]],
    [1, [217, 45, 32]],
  ] as const
  for (let i = 1; i < stops.length; i++) {
    const [p1, c1] = stops[i]
    const [p0, c0] = stops[i - 1]
    if (x <= p1) {
      const f = (x - p0) / (p1 - p0)
      const c = c0.map((a, j) => Math.round(a + (c1[j] - a) * f))
      return `rgb(${c[0]},${c[1]},${c[2]})`
    }
  }
  return 'rgb(217,45,32)'
}

export function colorFor(i: number): string {
  return PALETTE[i % PALETTE.length]
}
