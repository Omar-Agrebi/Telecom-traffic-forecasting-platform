import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from './client'
import type {
  AlertRow,
  CalendarInfo,
  CellsResponse,
  Dataset,
  DevicesSummary,
  Estimate,
  Experiment,
  ExperimentConfig,
  ExperimentForecasts,
  ForecastConfig,
  ForecastJob,
  ForecastPoint,
  GroundTruth,
  Leaderboard,
  MetricsResponse,
  ModelInfo,
  OriginsResponse,
  PeriodProfiles,
  Progress,
  SeriesResponse,
  SystemInfo,
  UploadResult,
  ValidationReport,
  WeekdayProfile,
} from './types'

const enc = encodeURIComponent

// ---------------------------------------------------------------- health / system

export const useHealth = () =>
  useQuery({ queryKey: ['health'], queryFn: () => api.get<Record<string, unknown>>('/health'), retry: 0, refetchInterval: 30000 })

export const useSystem = () => useQuery({ queryKey: ['system'], queryFn: () => api.get<SystemInfo>('/system'), staleTime: 60000 })

/** Fast subset of /system (no torch import, no Open-Meteo check): versions, CPU, RAM, storage. */
export const useSystemBasic = () =>
  useQuery({ queryKey: ['system', 'basic'], queryFn: () => api.get<SystemInfo>('/system', { check_apis: false, gpu: false }), staleTime: 60000 })

export const useCalendar = () =>
  useQuery({ queryKey: ['calendar'], queryFn: () => api.get<CalendarInfo>('/calendar'), staleTime: Infinity })

// ---------------------------------------------------------------- datasets

export const useDatasets = () => useQuery({ queryKey: ['datasets'], queryFn: () => api.get<Dataset[]>('/datasets') })

export const useDataset = (id: string | undefined) =>
  useQuery({ queryKey: ['dataset', id], queryFn: () => api.get<Dataset>(`/datasets/${enc(id!)}`), enabled: !!id })

export const useValidation = (id: string | undefined) =>
  useQuery({
    queryKey: ['validation', id],
    queryFn: () => api.get<ValidationReport>(`/datasets/${enc(id!)}/validation`),
    enabled: !!id,
  })

export const useCells = (id: string | undefined) =>
  useQuery({
    queryKey: ['cells', id],
    queryFn: () => api.get<CellsResponse>(`/datasets/${enc(id!)}/cells`),
    enabled: !!id,
    staleTime: 5 * 60000,
  })

export interface SeriesArgs {
  datasetId?: string
  cellIds: string[]
  start?: string
  end?: string
  freq?: string
  columns?: string[]
  maxPoints?: number
}

export const useSeries = (a: SeriesArgs) =>
  useQuery({
    queryKey: ['series', a],
    queryFn: ({ signal }) =>
      api.get<SeriesResponse>(
        `/datasets/${enc(a.datasetId!)}/series`,
        { cell_id: a.cellIds, start: a.start, end: a.end, freq: a.freq, columns: a.columns, max_points: a.maxPoints },
        signal,
      ),
    enabled: !!a.datasetId && a.cellIds.length > 0,
    placeholderData: keepPreviousData,
    staleTime: 5 * 60000,
  })

export const usePeriodProfiles = (datasetId?: string, cellId?: string, target?: string) =>
  useQuery({
    queryKey: ['profiles', 'period', datasetId, cellId, target],
    queryFn: () =>
      api.get<PeriodProfiles>(`/datasets/${enc(datasetId!)}/profiles`, { by: 'period', cell_id: cellId, target }),
    enabled: !!datasetId,
    staleTime: 5 * 60000,
  })

export const useWeekdayProfile = (datasetId?: string, cellId?: string, target?: string, period?: string) =>
  useQuery({
    queryKey: ['profiles', 'weekday', datasetId, cellId, target, period],
    queryFn: () =>
      api.get<WeekdayProfile>(`/datasets/${enc(datasetId!)}/profiles`, {
        by: 'weekday',
        cell_id: cellId,
        target,
        period: period || undefined,
      }),
    enabled: !!datasetId,
    placeholderData: keepPreviousData,
    staleTime: 5 * 60000,
  })

export const useDevicesSummary = (datasetId?: string, enabled = true) =>
  useQuery({
    queryKey: ['devices', datasetId],
    queryFn: () => api.get<DevicesSummary>(`/datasets/${enc(datasetId!)}/devices/summary`),
    enabled: !!datasetId && enabled,
    staleTime: Infinity,
    retry: 0,
  })

export const useGroundTruth = (datasetId?: string, cellId?: string, enabled = true) =>
  useQuery({
    queryKey: ['events', datasetId, cellId],
    queryFn: () => api.get<GroundTruth>(`/datasets/${enc(datasetId!)}/events`, { cell_id: cellId }),
    enabled: !!datasetId && enabled,
    staleTime: Infinity,
    retry: 0,
  })

export function useUploadDataset() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (v: { file: File; cellsFile?: File | null; name?: string }) => {
      const fd = new FormData()
      fd.append('file', v.file)
      if (v.cellsFile) fd.append('cells_file', v.cellsFile)
      if (v.name) fd.append('name', v.name)
      return api.post<UploadResult>('/datasets/upload', fd)
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ['datasets'] }),
  })
}

export function useAcceptDataset() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => api.post<Dataset>(`/datasets/${enc(id)}/accept`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['datasets'] }),
  })
}

export function useDeleteDataset() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => api.del<{ deleted: string }>(`/datasets/${enc(id)}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['datasets'] }),
  })
}

// ---------------------------------------------------------------- models / experiments

export const useModels = () =>
  useQuery({ queryKey: ['models'], queryFn: () => api.get<ModelInfo[]>('/models'), staleTime: 5 * 60000 })

export const useExperiments = (opts?: { datasetId?: string; poll?: boolean }) =>
  useQuery({
    queryKey: ['experiments', opts?.datasetId],
    queryFn: () => api.get<Experiment[]>('/experiments', { dataset_id: opts?.datasetId }),
    refetchInterval: (q) =>
      opts?.poll && (q.state.data ?? []).some((e) => e.status === 'queued' || e.status === 'running') ? 3000 : false,
  })

export const useExperiment = (id?: string, poll = false) =>
  useQuery({
    queryKey: ['experiment', id],
    queryFn: () => api.get<Experiment>(`/experiments/${enc(id!)}`),
    enabled: !!id,
    refetchInterval: (q) => (poll && q.state.data && ['queued', 'running'].includes(q.state.data.status) ? 2000 : false),
  })

export const useProgressPoll = (id: string | undefined, enabled: boolean) =>
  useQuery({
    queryKey: ['progress', id],
    queryFn: () => api.get<Progress>(`/experiments/${enc(id!)}/progress`, { log_lines: 60 }),
    enabled: !!id && enabled,
    refetchInterval: (q) => (q.state.data && ['done', 'failed', 'cancelled'].includes(q.state.data.status) ? false : 2000),
  })

export function useEstimate(cfg: ExperimentConfig | null) {
  return useQuery({
    queryKey: ['estimate', cfg],
    queryFn: () => api.post<Estimate>('/estimate', cfg),
    enabled: !!cfg,
    retry: 0,
    staleTime: 30000,
  })
}

export function useCreateExperiment() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (cfg: ExperimentConfig) => api.post<Experiment>('/experiments', cfg),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['experiments'] }),
  })
}

export function useCancelExperiment() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => api.post<Experiment>(`/experiments/${enc(id)}/cancel`),
    onSuccess: (_d, id) => {
      qc.invalidateQueries({ queryKey: ['experiments'] })
      qc.invalidateQueries({ queryKey: ['experiment', id] })
    },
  })
}

export function useDeleteExperiment() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => api.del<{ deleted: string }>(`/experiments/${enc(id)}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['experiments'] }),
  })
}

export const useKpis = (id: string | undefined) =>
  useQuery({
    queryKey: ['kpis', id],
    queryFn: () => api.get<import('./types').Kpis>(`/datasets/${enc(id!)}/kpis`),
    enabled: !!id,
    staleTime: 60000,
  })

export const useLeaderboard = (id?: string, metric = 'mase', segment?: string, enabled = true, ensembles = false) =>
  useQuery({
    queryKey: ['leaderboard', id, metric, segment, ensembles],
    queryFn: () =>
      api.get<Leaderboard>(`/experiments/${enc(id!)}/leaderboard`, {
        metric,
        segment: segment && segment !== 'all' ? segment : undefined,
        ensembles: ensembles ? 1 : undefined,
      }),
    enabled: !!id && enabled,
    placeholderData: keepPreviousData,
    retry: 0,
  })

export const useMetrics = (id: string | undefined, by: 'model' | 'cell' | 'segment' | 'horizon', enabled = true) =>
  useQuery({
    queryKey: ['metrics', id, by],
    queryFn: () => api.get<MetricsResponse>(`/experiments/${enc(id!)}/metrics`, { by }),
    enabled: !!id && enabled,
    retry: 0,
    staleTime: 5 * 60000,
  })

export const useOrigins = (id?: string, enabled = true) =>
  useQuery({
    queryKey: ['origins', id],
    queryFn: () => api.get<OriginsResponse>(`/experiments/${enc(id!)}/origins`),
    enabled: !!id && enabled,
    retry: 0,
  })

export const useExperimentForecasts = (
  id: string | undefined,
  cellId: string | undefined,
  models: string[],
  origin: string | undefined,
  historyDays = 7,
) =>
  useQuery({
    queryKey: ['exp-forecasts', id, cellId, models, origin, historyDays],
    queryFn: () =>
      api.get<ExperimentForecasts>(`/experiments/${enc(id!)}/forecasts`, {
        cell_id: cellId,
        model: models,
        origin,
        history_days: historyDays,
      }),
    enabled: !!id && !!cellId && models.length > 0,
    placeholderData: keepPreviousData,
    retry: 0,
  })

// ---------------------------------------------------------------- forecast mode

export const useForecastJobs = () =>
  useQuery({ queryKey: ['forecasts'], queryFn: () => api.get<ForecastJob[]>('/forecasts'), retry: 0, refetchInterval: (q) => ((q.state.data ?? []).some((f) => f.status === 'queued' || f.status === 'running') ? 3000 : false) })

export const useForecastJob = (id?: string) =>
  useQuery({
    queryKey: ['forecast', id],
    queryFn: () => api.get<ForecastJob>(`/forecasts/${enc(id!)}`),
    enabled: !!id,
    refetchInterval: (q) => (q.state.data && ['queued', 'running'].includes(q.state.data.status) ? 2000 : false),
  })

/** Alert rows (one per cell) computed by the backend at the job's threshold. */
export const useForecastAlerts = (id: string | undefined, enabled: boolean) =>
  useQuery({
    queryKey: ['forecast-alerts', id],
    queryFn: async () => {
      const r = await api.get<{ forecast_id: string; threshold_pct: number | null; n_alerts: number; rows: AlertRow[] }>(
        `/forecasts/${enc(id!)}/alerts`,
      )
      return r.rows ?? []
    },
    enabled: !!id && enabled,
    retry: 0,
  })

/** Forecast points (all cells when cellId is undefined). */
export const useForecastPoints = (id: string | undefined, cellId: string | undefined, enabled: boolean) =>
  useQuery({
    queryKey: ['forecast-points', id, cellId],
    queryFn: async () => {
      const r = await api.get<{ forecast_id: string; rows: ForecastPoint[] }>(`/forecasts/${enc(id!)}/forecast`, { cell_id: cellId })
      return r.rows ?? []
    },
    enabled: !!id && enabled,
    placeholderData: keepPreviousData,
    retry: 0,
  })

export function useCancelForecast() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => api.post<ForecastJob>(`/forecasts/${enc(id)}/cancel`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['forecasts'] }),
  })
}

export function useCreateForecast() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (cfg: ForecastConfig) => api.post<ForecastJob>('/forecasts', cfg),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['forecasts'] }),
  })
}

export const useDiagnostics = (id: string | undefined, segment?: string, enabled = true, ensembles = false) =>
  useQuery({
    queryKey: ['diagnostics', id, segment ?? 'all', ensembles],
    queryFn: () =>
      api.get<import('./types').Diagnostics>(`/experiments/${enc(id!)}/diagnostics`, {
        segment: segment && segment !== 'all' ? segment : undefined,
        ensembles: ensembles ? 1 : undefined,
      }),
    enabled: !!id && enabled,
    placeholderData: keepPreviousData,
    retry: 0,
    staleTime: 5 * 60000,
  })

// ---------------------------------------------------------------- explainability (tree models)

/** Gain / SHAP explanations of the tree models; `features` adds dependence samples for those features. */
export const useExplain = (id: string | undefined, features?: string, enabled = true) =>
  useQuery({
    queryKey: ['explain', id, features ?? ''],
    queryFn: () => api.get<import('./types').ExplainResponse>(`/experiments/${enc(id!)}/explain`, { features: features || undefined }),
    enabled: !!id && enabled,
    placeholderData: keepPreviousData,
    retry: 0,
    staleTime: 5 * 60000,
  })

/** Post-hoc explanations for an experiment run before the artefacts existed (refits the last fold). */
export function useComputeExplain(id: string | undefined) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => api.post<import('./types').ExplainResponse>(`/experiments/${enc(id!)}/explain`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['explain', id] }),
  })
}
