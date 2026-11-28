import { Checkbox } from '@/components/ui/checkbox'
import { Select } from '@/components/ui/select'
import { t } from '@/i18n'
import type { ModelPreset } from './insights'
import { modelColor } from './palette'

export function ModelFilter({
  order,
  selected,
  preset,
  onChange,
}: {
  order: string[]
  selected: string[]
  preset: ModelPreset
  onChange: (preset: ModelPreset, models: string[]) => void
}) {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 rounded-lg border border-border bg-card px-3 py-2">
      <span className="text-xs font-medium uppercase tracking-wide text-muted-foreground">{t.resultsX.modelFilter}</span>
      <Select
        className="w-44"
        aria-label={t.resultsX.modelFilter}
        value={preset === 'custom' ? '' : preset}
        onValueChange={(v) => onChange(v as ModelPreset, [])}
        options={[
          ...(preset === 'custom' ? [{ value: '', label: '—' }] : []),
          { value: 'all', label: t.resultsX.presets.all },
          { value: 'top', label: t.resultsX.presets.top },
          { value: 'family', label: t.resultsX.presets.family },
        ]}
      />
      {order.map((m) => (
        <Checkbox
          key={m}
          checked={selected.includes(m)}
          onCheckedChange={(on) => onChange('custom', on ? order.filter((x) => x === m || selected.includes(x)) : selected.filter((x) => x !== m))}
          label={
            <span className="inline-flex items-center gap-1.5 text-xs">
              <span aria-hidden className="size-2.5 rounded-full" style={{ background: modelColor(m) }} />
              {m}
            </span>
          }
        />
      ))}
    </div>
  )
}
