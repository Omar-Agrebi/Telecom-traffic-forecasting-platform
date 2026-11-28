import { useMemo } from 'react'
import type { Cell } from '@/api/types'
import { Select } from '@/components/ui/select'
import { label, t } from '@/i18n'
import { parseScope, scopeKey } from './vizUtils'
import type { Scope } from './vizApi'

/** One select: all cells, an area type, or a single cell. */
export function ScopePicker({ cells, value, onChange, className = 'w-56' }: { cells: Cell[]; value: Scope; onChange: (s: Scope) => void; className?: string }) {
  const areas = useMemo(() => Array.from(new Set(cells.map((c) => c.area_type).filter((a): a is string => !!a))).sort(), [cells])
  return (
    <Select
      className={className}
      aria-label={t.dataX.scope}
      value={scopeKey(value)}
      onValueChange={(v) => onChange(parseScope(v))}
      options={[
        { value: 'all', label: t.dataX.scopeAll },
        ...areas.map((a) => ({ value: `area:${a}`, label: `${t.dataX.scopeArea}: ${label(t.area, a)}` })),
        ...cells.map((c) => ({ value: `cell:${c.cell_id}`, label: `${c.cell_id} (${label(t.area, c.area_type)})` })),
      ]}
    />
  )
}

export function ChartTitle({ title, hint }: { title: string; hint?: string }) {
  return (
    <div className="mb-1">
      <div className="text-sm font-medium">{title}</div>
      {hint && <div className="text-xs text-muted-foreground">{hint}</div>}
    </div>
  )
}
