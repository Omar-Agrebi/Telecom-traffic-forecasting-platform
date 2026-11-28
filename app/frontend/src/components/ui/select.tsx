import type { SelectHTMLAttributes } from 'react'
import { ChevronDown } from 'lucide-react'
import { cn } from '@/lib/utils'

export interface SelectOption {
  value: string
  label: string
  disabled?: boolean
}

export interface SelectProps extends Omit<SelectHTMLAttributes<HTMLSelectElement>, 'onChange'> {
  options: SelectOption[]
  onValueChange?: (v: string) => void
}

/** Native select styled like the shadcn trigger (accessible and keyboard friendly by default). */
export function Select({ className, options, onValueChange, ...p }: SelectProps) {
  return (
    <div className={cn('relative inline-flex min-w-0', className)}>
      <select
        className="h-9 w-full min-w-0 cursor-pointer appearance-none truncate rounded-md border border-input bg-card pl-3 pr-8 text-sm shadow-xs focus:outline-none focus:ring-2 focus:ring-ring disabled:opacity-50"
        onChange={(e) => onValueChange?.(e.target.value)}
        {...p}
      >
        {options.map((o) => (
          <option key={o.value} value={o.value} disabled={o.disabled}>
            {o.label}
          </option>
        ))}
      </select>
      <ChevronDown className="pointer-events-none absolute right-2 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
    </div>
  )
}
