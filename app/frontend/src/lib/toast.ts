export type ToastKind = 'success' | 'error' | 'info'
export interface ToastItem {
  id: number
  kind: ToastKind
  message: string
}

type Listener = (items: ToastItem[]) => void
let items: ToastItem[] = []
let nextId = 1
const listeners = new Set<Listener>()

const emit = () => listeners.forEach((l) => l(items))

export function dismissToast(id: number) {
  items = items.filter((i) => i.id !== id)
  emit()
}

function push(kind: ToastKind, message: string, ms = 5000) {
  if (items.some((i) => i.kind === kind && i.message === message)) return
  const id = nextId++
  items = [...items.slice(-3), { id, kind, message }]
  emit()
  window.setTimeout(() => dismissToast(id), kind === 'error' ? ms + 3000 : ms)
}

export const toast = {
  success: (m: string) => push('success', m),
  error: (m: string) => push('error', m),
  info: (m: string) => push('info', m),
}

export function subscribeToasts(l: Listener): () => void {
  listeners.add(l)
  l(items)
  return () => {
    listeners.delete(l)
  }
}
