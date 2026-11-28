import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { api } from '@/api/client'

const enc = encodeURIComponent

export type CapStatus = 'over' | 'risk6' | 'risk12' | 'risk_h' | 'ok'

export interface CapCell {
  cell_id: string
  site_id?: number | null
  band?: string | null
  bandwidth_mhz?: number | null
  capacity_mbps?: number | null
  area_type?: string | null
  lat?: number | null
  lon?: number | null
  current_p95_load: number | null
  level_now: number | null
  growth_pct_month: number | null
  growth_lo_pct_month: number | null
  growth_hi_pct_month: number | null
  months_to_threshold: number | null
  months_earliest: number | null
  months_latest: number | null
  months_trend: number | null
  load_12m: number | null
  peak_load_horizon: number | null
  peak_p90_horizon: number | null
  status: CapStatus
}

export interface CapArea {
  area_type: string
  n_cells: number
  median_current_load: number | null
  max_current_load: number | null
  median_growth_pct_month: number | null
  cells_over_now: number
  cells_at_risk_6m: number
  cells_at_risk_12m: number
  cells_at_risk_horizon: number
  median_months: number | null
}

export interface CapacityData {
  dataset_id: string
  threshold: number
  horizon_months: number
  history: { first_week: string; last_week: string; n_weeks: number }
  kpis: {
    n_cells: number
    cells_over_now: number
    cells_at_risk_6m: number
    cells_at_risk_12m: number
    cells_at_risk_horizon: number
    median_months: number | null
    median_months_trend: number | null
    worst_cell: Partial<CapCell> | null
    network_p95_load: number | null
    median_growth_pct_month: number | null
    max_current_load: number | null
  }
  cells: CapCell[]
  areas: CapArea[]
  seasonal_effects_pct: Record<string, Record<string, number>>
  assumptions: string[]
  notes: string[]
  method: string
}

export interface CapCellDetail {
  cell_id: string
  area_type?: string
  band?: string
  capacity_mbps?: number
  threshold: number
  factor: number
  history: { week: string[]; p95_load: number[]; adjusted: number[]; fitted: number[] }
  projection: { week: string[]; p10: number[]; p50: number[]; p90: number[] }
  current_p95_load: number | null
  growth_pct_month: number | null
  growth_ci_pct_month: [number | null, number | null]
  months_to_threshold: number | null
  months_earliest: number | null
  months_latest: number | null
  months_trend: number | null
}

export interface ScenarioParams {
  threshold: number
  horizon_months: number
  subscriber_growth_pct_year: number
  subscriber_weight: number
  event_uplift_pct: number
  event_cells: string[]
  weather_uplift_pct: number
  extra_bandwidth_mhz: number
  upgrade_mode: 'none' | 'at_risk' | 'all' | 'selected'
  upgrade_cells: string[]
}

export type CapAction = 'ok' | 'steering' | 'carrier' | 'small_cell'

export interface ScenarioCell {
  cell_id: string
  action: CapAction
  detail: string
  months_to_threshold: number | null
  months_earliest: number | null
  months_latest: number | null
  months_base: number | null
  required_capacity_mbps: number
  extra_capacity_needed_mbps: number
  site_id?: number
  band?: string
  area_type?: string
  lat?: number
  lon?: number
  capacity_mbps: number
  capacity_after_mbps: number
  upgraded: boolean
  factor: number
  demand_factor: number
  base_now: number | null
  scenario_now: number | null
  base_peak_horizon: number | null
  scenario_peak_horizon: number | null
}

export interface ScenarioSummary {
  cells_over_now: number
  cells_over_horizon: number
  cells_at_risk_6m: number
  cells_at_risk_12m: number
  median_months: number | null
  p95_load_now: number | null
  p95_peak_horizon: number | null
  max_peak_horizon: number | null
}

export interface ScenarioResult {
  dataset_id: string
  params: ScenarioParams
  unknown_cells: string[]
  summary: { base: ScenarioSummary; scenario: ScenarioSummary; cells_needing_upgrade: number; cells_upgraded: number; added_capacity_mbps: number }
  actions: Record<CapAction, number>
  distribution: { step: number; top: number; bins: number[]; base_now: number[]; scenario_now: number[]; scenario_peak_horizon: number[] }
  cells: ScenarioCell[]
  rules: string[]
  notes: string[]
}

export const DEFAULT_SCENARIO: Omit<ScenarioParams, 'threshold'> = {
  horizon_months: 12,
  subscriber_growth_pct_year: 0,
  subscriber_weight: 1,
  event_uplift_pct: 0,
  event_cells: [],
  weather_uplift_pct: 0,
  extra_bandwidth_mhz: 0,
  upgrade_mode: 'none',
  upgrade_cells: [],
}

export const useCapacity = (datasetId: string | undefined, threshold: number, horizon: number) =>
  useQuery({
    queryKey: ['capacity', datasetId, threshold, horizon],
    queryFn: () => api.get<CapacityData>(`/datasets/${enc(datasetId!)}/capacity`, { threshold, horizon_months: horizon }),
    enabled: !!datasetId,
    placeholderData: keepPreviousData,
    staleTime: 5 * 60_000,
  })

export const useCapacityCell = (
  datasetId: string | undefined,
  cellId: string | undefined,
  threshold: number,
  horizon: number,
  factor = 1,
  extraGrowth = 0,
  enabled = true,
) =>
  useQuery({
    queryKey: ['capacity-cell', datasetId, cellId, threshold, horizon, factor, extraGrowth],
    queryFn: () =>
      api.get<CapCellDetail>(`/datasets/${enc(datasetId!)}/capacity/cells/${enc(cellId!)}`, {
        threshold,
        horizon_months: horizon,
        factor,
        extra_growth_pct_year: extraGrowth,
      }),
    enabled: !!datasetId && !!cellId && enabled,
    placeholderData: keepPreviousData,
    staleTime: 5 * 60_000,
  })

export const useScenario = (datasetId: string | undefined, params: ScenarioParams) =>
  useQuery({
    queryKey: ['capacity-scenario', datasetId, params],
    queryFn: () => api.post<ScenarioResult>(`/datasets/${enc(datasetId!)}/capacity/scenario`, params),
    enabled: !!datasetId,
    placeholderData: keepPreviousData,
    staleTime: 5 * 60_000,
  })

/** True when the scenario changes nothing compared with the base forecast. */
export function isNeutral(p: ScenarioParams): boolean {
  return (
    p.subscriber_growth_pct_year === 0 &&
    p.subscriber_weight === 1 &&
    (p.event_uplift_pct === 0 || p.event_cells.length === 0) &&
    p.weather_uplift_pct === 0 &&
    (p.extra_bandwidth_mhz === 0 || p.upgrade_mode === 'none')
  )
}
