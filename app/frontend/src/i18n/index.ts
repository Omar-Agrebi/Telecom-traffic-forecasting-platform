import { en, type Strings } from './en'

/** Registered languages. Add `fr` here once fr.ts exists. */
export const dictionaries: Record<string, Strings> = { en }

export const lang = 'en'

export const t: Strings = dictionaries[lang]

/** Replace {name} placeholders. */
export function fmt(s: string, vars: Record<string, string | number>): string {
  return s.replace(/\{(\w+)\}/g, (_m, k: string) => (k in vars ? String(vars[k]) : `{${k}}`))
}

/** Label lookup in a map with a fallback to the raw key. */
export function label(map: Record<string, string>, key: string | null | undefined): string {
  if (key == null) return '—'
  return map[key] ?? key
}
