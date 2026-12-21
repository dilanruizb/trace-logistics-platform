import { Link } from "react-router"

import { EmptyState } from "@/components/data-states"
import { useCustomerScope } from "@/features/customers/use-customers"
import { kindIcon, REF_TYPE_LABELS, refPath } from "@/lib/audit-labels"
import { formatDateTime } from "@/lib/format"
import { formatQuantity } from "@/lib/quantity"
import type { TraceEvent } from "@/types/audit"

/**
 * Línea de tiempo cronológica (tal como la devuelve el backend: del origen al fin) con un ícono
 * por tipo de evento y enlaces a los registros referenciados. El actor solo se muestra si el
 * backend lo envía (nunca para usuarios de cliente).
 */
export function TraceEventList({
  events,
  label,
  emptyTitle = "Todavía no hay eventos registrados.",
}: {
  events: TraceEvent[]
  label: string
  emptyTitle?: string
}) {
  const scope = useCustomerScope()
  if (events.length === 0) return <EmptyState title={emptyTitle} />
  return (
    <ol className="flex flex-col" aria-label={label}>
      {events.map((event, index) => {
        const Icon = kindIcon(event.kind)
        const path = event.ref ? refPath(event.ref.type, event.ref.id, scope) : null
        const refLabel = event.ref
          ? `${REF_TYPE_LABELS[event.ref.type.toUpperCase()] ?? event.ref.type}${event.ref.number ? ` ${event.ref.number}` : ""}`
          : null
        const last = index === events.length - 1
        return (
          <li key={event.id} className="relative flex gap-3 pb-6 last:pb-0">
            {!last && (
              <span className="absolute top-8 bottom-0 left-4 w-px bg-border" aria-hidden="true" />
            )}
            <span className="z-10 flex size-8 shrink-0 items-center justify-center rounded-full border bg-card text-muted-foreground">
              <Icon className="size-4" aria-hidden="true" />
            </span>
            <div className="flex min-w-0 flex-1 flex-col gap-1">
              <div className="flex flex-wrap items-baseline gap-x-2">
                <span className="text-sm font-medium">{event.title}</span>
                <time dateTime={event.occurred_at} className="text-xs text-muted-foreground">
                  {formatDateTime(event.occurred_at)}
                </time>
              </div>
              {event.description && <p className="text-sm">{event.description}</p>}
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
                {refLabel &&
                  (path ? (
                    <Link to={path} className="font-medium text-foreground hover:underline">
                      {refLabel}
                    </Link>
                  ) : (
                    <span>{refLabel}</span>
                  ))}
                {event.quantity !== null && event.quantity !== undefined && (
                  <span>Cantidad: {formatQuantity(event.quantity)}</span>
                )}
                {event.warehouse_code && <span>Depósito {event.warehouse_code}</span>}
                {event.actor && <span>{event.actor.full_name}</span>}
              </div>
            </div>
          </li>
        )
      })}
    </ol>
  )
}
