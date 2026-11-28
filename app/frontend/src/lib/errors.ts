import { isApiError } from '@/api/client'
import { t } from '@/i18n'

/** Human message for an API error, with hints for the common cases. */
export function errorMessage(e: unknown): string {
  if (isApiError(e)) {
    if (e.status === 0) return `${t.app.backendDown}. ${t.app.backendDownHint}`
    return e.detail
  }
  return e instanceof Error ? e.message : String(e)
}
