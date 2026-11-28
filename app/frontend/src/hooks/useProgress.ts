import { useEffect, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { apiUrl } from '@/api/client'
import { useProgressPoll } from '@/api/hooks'
import type { Progress } from '@/api/types'

const TERMINAL = ['done', 'failed', 'cancelled', 'deleted']

/**
 * Live progress of an experiment: Server-Sent Events first, polling every 2 s as a fallback
 * (if EventSource is missing or the stream errors before finishing).
 */
export function useProgress(id: string | undefined) {
  const [sse, setSse] = useState<Progress | null>(null)
  const [mode, setMode] = useState<'sse' | 'poll'>(typeof EventSource === 'undefined' ? 'poll' : 'sse')
  const qc = useQueryClient()

  useEffect(() => {
    if (!id || mode !== 'sse') return
    const es = new EventSource(apiUrl(`/experiments/${encodeURIComponent(id)}/progress`, { stream: 1, log_lines: 60 }))
    let finished = false
    es.addEventListener('progress', (ev) => {
      try {
        const p = JSON.parse((ev as MessageEvent).data) as Progress
        setSse(p)
        if (TERMINAL.includes(p.status)) finished = true
      } catch {
        /* ignore malformed event */
      }
    })
    es.addEventListener('end', () => {
      finished = true
      es.close()
      qc.invalidateQueries({ queryKey: ['experiment', id] })
      qc.invalidateQueries({ queryKey: ['experiments'] })
    })
    es.onerror = () => {
      es.close()
      if (!finished) setMode('poll')
    }
    return () => es.close()
  }, [id, mode, qc])

  const poll = useProgressPoll(id, mode === 'poll')
  const data = mode === 'poll' ? (poll.data ?? sse) : sse
  return { data, mode, error: mode === 'poll' ? poll.error : null }
}
