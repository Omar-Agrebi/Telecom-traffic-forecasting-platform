import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { api } from '@/api/client'

const enc = encodeURIComponent

/** Scope of a visual: all cells, one area type, or one cell. */
export interface Scope {
  cell_id?: string
  area_type?: string
}

export interface HeatmapData {
  target: string
  unit: string
  n_cells: number
  weekdays: string[]
  hours: number[]
  matrix: (number | null)[][]
}

export interface CalendarDay {
  date: string
  mb: number | null
  special_day: string
  period: string
  events: number
}
export interface CalendarData {
  target: string
  unit: string
  n_cells: number
  n_events: number
  days: CalendarDay[]
}

export interface CellMetric {
  cell_id: string
  site_id?: number | null
  band?: string | null
  bandwidth_mhz?: number | null
  capacity_mbps?: number | null
  lat?: number | null
  lon?: number | null
  area_type?: string | null
  zone_coverage?: string | null
  zone_dl_mbps?: number | null
  mean_traffic?: number | null
  missing_pct?: number | null
  mean_load?: number | null
  p95_load?: number | null
  max_load?: number | null
  avg_rsrp?: number | null
}
export interface CellMetrics {
  target: string
  unit: Record<string, string>
  cells: CellMetric[]
}

export interface LoadAreaStats {
  n_cells: number
  n: number
  mean: number | null
  max: number | null
  /** p5, p25, p50, p75, p95, p99 */
  box: number[]
  histogram: number[]
}
export interface LoadRank {
  cell_id: string
  area_type: string | null
  band: string | null
  capacity_mbps: number | null
  mean_load: number | null
  p95_load: number
  max_load: number | null
}
export interface LoadData {
  available: boolean
  histogram_edges: number[]
  areas: Record<string, LoadAreaStats>
  ranked: LoadRank[]
}

export interface PeriodProfilesViz {
  target: string
  unit: string
  hours: number[]
  profiles: Record<string, { mean: (number | null)[]; n_slots: number; daily_mean: number | null }>
}

export interface WeatherData {
  unit: string
  temperature: { lo: number; hi: number; n: number; ratio: number | null; ratio_afternoon: number | null }[]
  rain: { label: string; n: number; ratio: number | null }[]
}

export interface MixData {
  sample_files: string[]
  n_days: number
  hours: number[]
  unit: string
  by_device_type: Record<string, number[]>
  by_service_type: Record<string, number[]>
}

export interface QualityData {
  available: boolean
  start: string
  end: string
  outages: { cell_id: string; start: string; end: string; hours: number }[]
  anomalies: { cell_id: string; start: string; end: string; factor: number }[]
  outages_by_day: { date: string; n: number; hours: number }[]
  per_cell: { cell_id: string; area_type: string | null; missing_pct: number | null; n_outages: number; outage_hours: number; n_anomalies: number }[]
}

const base = (id: string) => `/datasets/${enc(id)}/viz`
const opts = { staleTime: 10 * 60000, retry: 0 } as const

export const useVizHeatmap = (id: string, s: Scope) =>
  useQuery({ queryKey: ['viz', 'heatmap', id, s], queryFn: () => api.get<HeatmapData>(`${base(id)}/heatmap`, { ...s }), placeholderData: keepPreviousData, ...opts })

export const useVizCalendar = (id: string, s: Scope) =>
  useQuery({ queryKey: ['viz', 'calendar', id, s], queryFn: () => api.get<CalendarData>(`${base(id)}/calendar`, { ...s }), placeholderData: keepPreviousData, ...opts })

export const useVizCells = (id: string) =>
  useQuery({ queryKey: ['viz', 'cells', id], queryFn: () => api.get<CellMetrics>(`${base(id)}/cells`), ...opts })

export const useVizLoad = (id: string) =>
  useQuery({ queryKey: ['viz', 'load', id], queryFn: () => api.get<LoadData>(`${base(id)}/load`), ...opts })

export const useVizPeriods = (id: string, s: Scope) =>
  useQuery({ queryKey: ['viz', 'periods', id, s], queryFn: () => api.get<PeriodProfilesViz>(`${base(id)}/periods`, { ...s }), placeholderData: keepPreviousData, ...opts })

export const useVizWeather = (id: string, s: Scope) =>
  useQuery({ queryKey: ['viz', 'weather', id, s], queryFn: () => api.get<WeatherData>(`${base(id)}/weather`, { ...s }), placeholderData: keepPreviousData, ...opts })

export const useVizMix = (id: string, enabled = true) =>
  useQuery({ queryKey: ['viz', 'mix', id], queryFn: () => api.get<MixData>(`${base(id)}/mix`), enabled, ...opts })

export const useVizQuality = (id: string) =>
  useQuery({ queryKey: ['viz', 'quality', id], queryFn: () => api.get<QualityData>(`${base(id)}/quality`), ...opts })
