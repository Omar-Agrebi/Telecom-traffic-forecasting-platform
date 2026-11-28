import { lazy, Suspense, type ReactNode } from 'react'
import { createBrowserRouter, Link, RouterProvider, useRouteError } from 'react-router-dom'
import { MutationCache, QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { Layout } from '@/components/Layout'
import { ThemeProvider } from '@/components/ThemeProvider'
import { PageSkeleton } from '@/components/States'
import { Button } from '@/components/ui/button'
import { t } from '@/i18n'
import { errorMessage } from '@/lib/errors'
import { toast } from '@/lib/toast'

const HomePage = lazy(() => import('@/pages/HomePage'))
const DataPage = lazy(() => import('@/pages/DataPage'))
const NewExperimentPage = lazy(() => import('@/pages/NewExperimentPage'))
const ExperimentsPage = lazy(() => import('@/pages/ExperimentsPage'))
const RunPage = lazy(() => import('@/pages/RunPage'))
const ResultsPage = lazy(() => import('@/pages/ResultsPage'))
const ComparePage = lazy(() => import('@/pages/ComparePage'))
const ForecastPage = lazy(() => import('@/pages/ForecastPage'))
const SettingsPage = lazy(() => import('@/pages/SettingsPage'))
const CapacityPage = lazy(() => import('@/pages/CapacityPage'))
const AnomaliesPage = lazy(() => import('@/pages/AnomaliesPage'))
const MethodologyPage = lazy(() => import('@/pages/MethodologyPage'))

const queryClient = new QueryClient({
  mutationCache: new MutationCache({ onError: (e) => toast.error(errorMessage(e)) }),
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false,
      retry: (n, e) => {
        const st = (e as unknown as { status?: number }).status
        return n < 1 && !(st != null && st > 0 && st < 500)
      },
    },
  },
})

function NotFound() {
  return (
    <div className="flex flex-col items-start gap-3 py-10">
      <h1 className="text-xl font-semibold">{t.app.notFound}</h1>
      <Link to="/">
        <Button variant="outline">{t.app.goHome}</Button>
      </Link>
    </div>
  )
}

function RouteError() {
  const err = useRouteError() as { message?: string } | undefined
  return (
    <div className="flex flex-col items-start gap-3 p-10">
      <h1 className="text-xl font-semibold">{t.app.pageError}</h1>
      <p className="max-w-2xl text-sm text-muted-foreground">{err?.message ?? String(err)}</p>
      <div className="flex gap-2">
        <Button onClick={() => window.location.reload()}>{t.app.reload}</Button>
        <Link to="/">
          <Button variant="outline">{t.app.goHome}</Button>
        </Link>
      </div>
    </div>
  )
}

const s = (el: ReactNode) => <Suspense fallback={<PageSkeleton />}>{el}</Suspense>

const router = createBrowserRouter([
  {
    path: '/',
    element: <Layout />,
    errorElement: <RouteError />,
    children: [
      { index: true, element: s(<HomePage />) },
      { path: 'data', element: s(<DataPage />) },
      { path: 'data/:datasetId', element: s(<DataPage />) },
      { path: 'data/:datasetId/cell/:cellId', element: s(<DataPage />) },
      { path: 'experiments', element: s(<ExperimentsPage />) },
      { path: 'experiments/new', element: s(<NewExperimentPage />) },
      { path: 'experiments/:id/run', element: s(<RunPage />) },
      { path: 'experiments/:id', element: s(<ResultsPage />) },
      { path: 'compare', element: s(<ComparePage />) },
      { path: 'anomalies', element: s(<AnomaliesPage />) },
      { path: 'anomalies/:datasetId', element: s(<AnomaliesPage />) },
      { path: 'forecast', element: s(<ForecastPage />) },
      { path: 'forecast/:id', element: s(<ForecastPage />) },
      { path: 'capacity', element: s(<CapacityPage />) },
      { path: 'settings', element: s(<SettingsPage />) },
      { path: 'methodology', element: s(<MethodologyPage />) },
      { path: '*', element: <NotFound /> },
    ],
  },
])

export default function App() {
  return (
    <ThemeProvider>
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    </ThemeProvider>
  )
}
