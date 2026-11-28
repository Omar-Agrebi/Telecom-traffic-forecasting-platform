import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { CheckCircle2, Upload } from 'lucide-react'
import { useAcceptDataset, useUploadDataset } from '@/api/hooks'
import type { UploadResult } from '@/api/types'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Field, Input } from '@/components/ui/input'
import { Alert, Progress } from '@/components/ui/misc'
import { t } from '@/i18n'
import { errorMessage } from '@/lib/errors'
import { ValidationReport } from './ValidationReport'

export function UploadPanel() {
  const [file, setFile] = useState<File | null>(null)
  const [cellsFile, setCellsFile] = useState<File | null>(null)
  const [name, setName] = useState('')
  const [result, setResult] = useState<UploadResult | null>(null)
  const upload = useUploadDataset()
  const accept = useAcceptDataset()
  const nav = useNavigate()

  const submit = () => {
    if (!file) return
    setResult(null)
    accept.reset()
    upload.mutate({ file, cellsFile, name: name.trim() || undefined }, { onSuccess: setResult })
  }

  return (
    <div className="flex flex-col gap-4">
      <Card>
        <CardHeader>
          <CardTitle>{t.data.upload}</CardTitle>
          <CardDescription>{t.data.uploadIntro}</CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
            <Field label={t.data.file}>
              <Input type="file" accept=".csv,.parquet,.pq" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
            </Field>
            <Field label={t.data.cellsFile}>
              <Input type="file" accept=".csv,.parquet,.pq" onChange={(e) => setCellsFile(e.target.files?.[0] ?? null)} />
            </Field>
            <Field label={t.data.name}>
              <Input value={name} onChange={(e) => setName(e.target.value)} placeholder={file?.name.replace(/\.[^.]+$/, '')} />
            </Field>
          </div>
          <div className="flex items-center gap-3">
            <Button disabled={!file || upload.isPending} onClick={submit}>
              <Upload /> {upload.isPending ? t.data.uploading : t.data.uploadBtn}
            </Button>
            {upload.isPending && <Progress value={60} className="max-w-60 animate-pulse" />}
          </div>
          {upload.error && <Alert variant="destructive" title={t.common.error}>{errorMessage(upload.error)}</Alert>}
        </CardContent>
      </Card>

      {result && (
        <Card>
          <CardHeader>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <CardTitle>
                {t.data.validation}: {result.dataset.name}
              </CardTitle>
              {result.dataset.status === 'pending' && !accept.isSuccess && (
                <Button disabled={accept.isPending} onClick={() => accept.mutate(result.dataset.id)}>
                  <CheckCircle2 /> {t.data.accept}
                </Button>
              )}
            </div>
          </CardHeader>
          <CardContent className="flex flex-col gap-3">
            {accept.isSuccess && (
              <Alert variant="success" title={t.data.accepted}>
                <Button size="sm" variant="outline" className="mt-1 w-fit" onClick={() => nav(`/data/${result.dataset.id}`)}>
                  {t.common.open}
                </Button>
              </Alert>
            )}
            {accept.error && <Alert variant="destructive" title={t.common.error}>{errorMessage(accept.error)}</Alert>}
            <ValidationReport report={result.validation} />
          </CardContent>
        </Card>
      )}
    </div>
  )
}
