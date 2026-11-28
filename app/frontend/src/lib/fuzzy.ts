/** Small subsequence fuzzy matcher. Higher score = better; null = no match. */
export function fuzzyScore(query: string, text: string): number | null {
  const q = query.trim().toLowerCase()
  if (!q) return 0
  const s = text.toLowerCase()
  const idx = s.indexOf(q)
  if (idx >= 0) return 1000 - idx - (s.length - q.length) * 0.1 + (idx === 0 || /[\s_\-/]/.test(s[idx - 1]) ? 50 : 0)
  let score = 0
  let pos = 0
  let streak = 0
  for (const ch of q) {
    if (ch === ' ') continue
    const found = s.indexOf(ch, pos)
    if (found < 0) return null
    streak = found === pos ? streak + 1 : 0
    score += 10 + streak * 5 - Math.min(found - pos, 10)
    if (found === 0 || /[\s_\-/]/.test(s[found - 1])) score += 8
    pos = found + 1
  }
  return score
}

/** Best score over several fields (title, keywords). */
export function fuzzyBest(query: string, fields: string[]): number | null {
  let best: number | null = null
  for (const f of fields) {
    const sc = fuzzyScore(query, f)
    if (sc != null && (best == null || sc > best)) best = sc
  }
  return best
}
