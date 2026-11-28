import { useEffect, useMemo, type ReactNode } from 'react'
import { CircleMarker, MapContainer, Popup, TileLayer, Tooltip, useMap } from 'react-leaflet'
import { latLngBounds } from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { cn } from '@/lib/utils'

export interface MapPoint {
  id: string
  lat: number
  lon: number
  color: string
  /** Radius in px (default 7). */
  radius?: number
  tooltip?: ReactNode
  /** Shown in a popup when the marker is clicked (e.g. mini stats and an open button). */
  popup?: ReactNode
  selected?: boolean
  muted?: boolean
}

function FitBounds({ points }: { points: MapPoint[] }) {
  const map = useMap()
  // refit only when the extent changes, not on every colour change
  const extent = points.length
    ? [Math.min(...points.map((p) => p.lat)), Math.min(...points.map((p) => p.lon)), Math.max(...points.map((p) => p.lat)), Math.max(...points.map((p) => p.lon))].map((x) => x.toFixed(4)).join(',')
    : ''
  useEffect(() => {
    if (!extent) return
    const [a, b, c, d] = extent.split(',').map(Number)
    map.fitBounds(latLngBounds([a, b], [c, d]).pad(0.08), { maxZoom: 14 })
  }, [map, extent])
  return null
}

/**
 * Leaflet map of cells with OpenStreetMap tiles. Cells of one site share coordinates, so markers are
 * nudged slightly around the site position to keep each one clickable.
 */
export function CellMap({
  points,
  onSelect,
  height = 420,
  className,
  legend,
}: {
  points: MapPoint[]
  onSelect?: (id: string) => void
  height?: number
  className?: string
  legend?: ReactNode
}) {
  const placed = useMemo(() => {
    const bySite = new Map<string, MapPoint[]>()
    for (const p of points) {
      const k = `${p.lat.toFixed(5)},${p.lon.toFixed(5)}`
      const arr = bySite.get(k) ?? []
      arr.push(p)
      bySite.set(k, arr)
    }
    const out: MapPoint[] = []
    for (const arr of bySite.values()) {
      arr.forEach((p, i) => {
        if (arr.length === 1) return out.push(p)
        const a = (2 * Math.PI * i) / arr.length
        const r = 0.0009
        out.push({ ...p, lat: p.lat + r * Math.sin(a), lon: p.lon + (r * Math.cos(a)) / Math.cos((p.lat * Math.PI) / 180) })
      })
    }
    return out
  }, [points])

  const center: [number, number] = [36.83, 10.17]
  return (
    <div className={cn('relative', className)} style={{ height }}>
      <MapContainer center={center} zoom={11} scrollWheelZoom={false} className="h-full w-full" style={{ height: '100%' }}>
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />
        <FitBounds points={placed} />
        {placed.map((p) => (
          <CircleMarker
            key={p.id}
            center={[p.lat, p.lon]}
            radius={p.radius ?? 7}
            pathOptions={{
              color: p.selected ? '#111' : '#fff',
              weight: p.selected ? 3 : 1.2,
              fillColor: p.color,
              fillOpacity: p.muted ? 0.35 : 0.9,
            }}
            eventHandlers={onSelect ? { click: () => onSelect(p.id) } : undefined}
          >
            {p.tooltip && <Tooltip direction="top">{p.tooltip}</Tooltip>}
            {p.popup && <Popup minWidth={190}>{p.popup}</Popup>}
          </CircleMarker>
        ))}
      </MapContainer>
      {legend && (
        <div className="pointer-events-none absolute bottom-2 left-2 z-[500] rounded-md border border-border bg-card/95 px-2 py-1.5 text-xs shadow-sm">
          {legend}
        </div>
      )}
    </div>
  )
}

export function LegendItem({ color, label }: { color: string; label: string }) {
  return (
    <span className="mr-3 inline-flex items-center gap-1.5">
      <span className="inline-block size-2.5 rounded-full" style={{ background: color }} />
      {label}
    </span>
  )
}

export function LoadLegend({ label, max = 1 }: { label: string; max?: number }) {
  return (
    <div className="flex flex-col gap-1">
      <span>{label}</span>
      <div className="flex items-center gap-1.5">
        <span>0</span>
        <span className="h-2 w-28 rounded" style={{ background: 'linear-gradient(90deg, rgb(26,143,76), rgb(231,196,33), rgb(255,121,0), rgb(217,45,32))' }} />
        <span>{Math.round(max * 100)} %</span>
      </div>
    </div>
  )
}
