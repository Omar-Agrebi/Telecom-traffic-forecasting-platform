import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { api } from '@/api/client'

const base = (id: string) => `/datasets/${encodeURIComponent(id)}/anomalies`
const opts = { staleTime: 5 * 60_000 }

export interface SweepPoint {
  threshold: number
  n_alerts: number
  tp: number
  fp: number
  explained: number
  precision: number | null
  precision_strict: number | null
  recall: number | null
  f1: number | null
  alerts_per_day: number
}

export interface EvalRow extends SweepPoint {
  n_truth: number
  hit: number
  alerts_per_day_unexplained: number
  mean_delay_h?: number | null
}

export interface DetectorSummary {
  label: string
  threshold: number
  sweep_train: SweepPoint[]
  sweep_test: SweepPoint[]
  train: EvalRow
  test: EvalRow
  full: EvalRow
}

export interface OutageMethod {
  hit: number
  recall: number | null
  n_alerts: number
  precision: number | null
  hours_covered: number
}

export interface AnomalySummary {
  dataset_id: string
  best: string
  detectors: Record<string, DetectorSummary>
  train_range: [string, string]
  test_range: [string, string]
  outages: { n_truth: number; total_outage_hours: number; missing_data: OutageMethod; level_drop: OutageMethod; note: string }
  truth: { anomalies: number; outages: number; events: number; anomalies_test: number; anomalies_train: number }
  n_cells: number
  grid: string
  method: Record<string, string | number>
}

export type DetLabel = 'TP' | 'FP' | 'explained'

export interface Detection {
  cell_id: string
  start: string
  end: string
  peak: string
  hours: number
  score: number
  label: DetLabel
}

export interface DetectionList {
  detector: string
  threshold: number
  range: [string, string]
  counts: Record<DetLabel, number>
  total: number
  detections: Detection[]
}

export interface Win {
  start: string
  end: string
}

export interface AnomalySeries {
  cell_id: string
  detector: string
  threshold: number
  timestamps: string[]
  actual: (number | null)[]
  expected: (number | null)[]
  upper: (number | null)[]
  lower: (number | null)[]
  score: (number | null)[]
  truth_anomalies: Win[]
  truth_outages: Win[]
  events: Win[]
  alerts: (Win & { label: DetLabel })[]
}

export const useAnomalySummary = (id: string | undefined) =>
  useQuery({ queryKey: ['anomaly', 'summary', id], queryFn: () => api.get<AnomalySummary>(`${base(id!)}/summary`), enabled: !!id, retry: false, ...opts })

export const useAnomalyDetections = (id: string | undefined, detector: string, threshold: number | undefined, label: string, enabled: boolean) =>
  useQuery({
    queryKey: ['anomaly', 'detections', id, detector, threshold, label],
    queryFn: () => api.get<DetectionList>(`${base(id!)}/detections`, { detector, threshold, label: label || undefined, limit: 300 }),
    enabled: !!id && enabled,
    placeholderData: keepPreviousData,
    ...opts,
  })

export const useAnomalySeries = (id: string | undefined, cell: string | undefined, detector: string, threshold: number | undefined, start?: string, end?: string) =>
  useQuery({
    queryKey: ['anomaly', 'series', id, cell, detector, threshold, start, end],
    queryFn: () => api.get<AnomalySeries>(`${base(id!)}/series`, { cell_id: cell, detector, threshold, start, end }),
    enabled: !!id && !!cell,
    placeholderData: keepPreviousData,
    ...opts,
  })
