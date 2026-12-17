import { EmptyState } from "@/components/data-states"
import { IncidentStatusBadge } from "@/components/incident-badges"
import { ToneBadge } from "@/components/status-badge"
import { formatDateTime } from "@/lib/format"
import { INCIDENT_EVENT_LABELS, INCIDENT_PRIORITY_LABELS } from "@/lib/incident-labels"
import type { IncidentEvent, IncidentPriority } from "@/types/incidents"

function text(data: IncidentEvent["data"], key: string): string | null {
  const value = data?.[key]
  return typeof value === "string" && value.trim() ? value : null
}

function priorityLabel(value: string | null): string | null {
  return value ? (INCIDENT_PRIORITY_LABELS[value as IncidentPriority] ?? value) : null
}

/** Línea de tiempo (más reciente al final, como la devuelve el backend: cronológica). */
export function IncidentTimeline({
  events,
  showInternal,
}: {
  events: IncidentEvent[]
  /** Los usuarios de cliente nunca ven eventos internos (el backend ya los omite). */
  showInternal: boolean
}) {
  const visible = events.filter((event) => showInternal || !event.is_internal)
  if (visible.length === 0) return <EmptyState title="Todavía no hay movimientos." />
  return (
    <ol className="flex flex-col gap-3" aria-label="Línea de tiempo">
      {visible.map((event) => {
        const note = text(event.data, "comment") ?? text(event.data, "reason")
        const fromPriority = priorityLabel(text(event.data, "from_priority"))
        const toPriority = priorityLabel(text(event.data, "to_priority"))
        return (
          <li key={event.id} className="flex flex-col gap-1 border-l-2 pl-4">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm font-medium">
                {INCIDENT_EVENT_LABELS[event.event_type] ?? event.event_type}
              </span>
              {event.to_status && (
                <span className="flex items-center gap-1 text-xs text-muted-foreground">
                  {event.from_status && (
                    <>
                      <IncidentStatusBadge status={event.from_status} />→
                    </>
                  )}
                  <IncidentStatusBadge status={event.to_status} />
                </span>
              )}
              {event.is_internal && <ToneBadge tone="neutral">Interno</ToneBadge>}
            </div>
            {toPriority && (
              <p className="text-sm">
                Prioridad: {fromPriority ? `${fromPriority} → ` : ""}
                {toPriority}
              </p>
            )}
            {note && <p className="text-sm">{note}</p>}
            <p className="text-xs text-muted-foreground">
              {event.actor?.full_name ?? "Sistema"} · {formatDateTime(event.created_at)}
            </p>
          </li>
        )
      })}
    </ol>
  )
}
