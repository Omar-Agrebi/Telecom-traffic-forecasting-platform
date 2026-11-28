import { useNavigate, useParams } from 'react-router-dom'
import { useDatasets } from '@/api/hooks'
import { PageHeader } from '@/components/Layout'
import { Empty, ErrorState, Loading } from '@/components/States'
import { Select } from '@/components/ui/select'
import { AnomalyLab } from '@/features/anomalies/AnomalyLab'
import { t } from '@/i18n'

export default function AnomaliesPage() {
  const { datasetId } = useParams()
  const nav = useNavigate()
  const ds = useDatasets()
  const ready = ds.data?.filter((d) => d.status === 'ready') ?? []
  const current = ready.find((d) => d.id === datasetId) ?? ready[0]
  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title={t.anomaly.title}
        description={t.anomaly.description}
        actions={
          current && ready.length > 1 ? (
            <Select className="w-full sm:w-64" value={current.id} aria-label={t.anomaly.dataset} onValueChange={(v) => nav(`/anomalies/${v}`)} options={ready.map((d) => ({ value: d.id, label: d.name }))} />
          ) : undefined
        }
      />
      {ds.isLoading ? (
        <Loading />
      ) : ds.error ? (
        <ErrorState error={ds.error} onRetry={() => ds.refetch()} />
      ) : !current ? (
        <Empty>{t.home.datasetMissing}</Empty>
      ) : (
        <AnomalyLab key={current.id} datasetId={current.id} />
      )}
    </div>
  )
}
