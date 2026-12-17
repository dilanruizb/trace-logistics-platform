import { History } from "lucide-react"

import { EmptyState, QueryError } from "@/components/data-states"
import { ShipmentStatusBadge } from "@/components/shipment-badges"
import { Skeleton } from "@/components/ui/skeleton"
import { useTracking } from "@/features/shipments/use-shipments"
import { formatDateTime } from "@/lib/format"
import { TRACKING_EVENT_TYPE_LABELS, TRACKING_SOURCE_LABELS } from "@/lib/shipment-labels"
import type { TrackingEvent } from "@/types/shipments"

export function TrackingEventItem({ event }: { event: TrackingEvent }) {
  return (
    <li className="relative flex flex-col gap-1 border-l-2 pb-5 pl-4 last:pb-0">
      <span
        className="absolute top-1.5 -left-[5px] size-2 rounded-full bg-primary"
        aria-hidden="true"
      />
      <div className="flex flex-wrap items-center gap-2">
        <ShipmentStatusBadge status={event.status} />
        <span className="text-xs text-muted-foreground">
          {TRACKING_EVENT_TYPE_LABELS[event.event_type] ?? event.event_type}
        </span>
      </div>
      <p className="text-sm font-medium">{formatDateTime(event.occurred_at)}</p>
      {event.location_text && (
        <p className="text-sm">
          Ubicación declarada: {event.location_text}{" "}
          <span className="text-xs text-muted-foreground">(sin verificar)</span>
        </p>
      )}
      {event.notes && <p className="text-sm">{event.notes}</p>}
      <p className="text-xs text-muted-foreground">
        {TRACKING_SOURCE_LABELS[event.source] ?? event.source}
        {event.recorded_by && ` · ${event.recorded_by.full_name}`}
      </p>
    </li>
  )
}

/** Línea de tiempo de seguimiento de un envío (`GET /shipments/{id}/tracking`). */
export function TrackingTimeline({ shipmentId }: { shipmentId: string }) {
  const { data, error, isPending, isError, isFetching, refetch } = useTracking(shipmentId)
  if (isPending) {
    return (
      <div className="flex flex-col gap-3">
        <span role="status" className="sr-only">
          Cargando seguimiento…
        </span>
        <Skeleton className="h-12 w-full" />
        <Skeleton className="h-12 w-full" />
      </div>
    )
  }
  if (isError) {
    return (
      <QueryError
        title="No se pudo cargar el seguimiento."
        error={error}
        onRetry={() => void refetch()}
        retrying={isFetching}
      />
    )
  }
  if (data.items.length === 0) {
    return <EmptyState icon={History} title="Todavía no hay eventos de seguimiento." />
  }
  // Más reciente primero.
  const events = [...data.items].reverse()
  return (
    <ol className="flex flex-col" aria-label="Seguimiento">
      {events.map((event) => (
        <TrackingEventItem key={event.id} event={event} />
      ))}
    </ol>
  )
}
