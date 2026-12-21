import { ArrowLeft } from "lucide-react"
import { Link, useParams } from "react-router"

import { EmptyState, QueryError } from "@/components/data-states"
import { PageHeader } from "@/components/page-header"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { TraceEventList } from "@/features/traceability/trace-event-list"
import { useTimeline } from "@/features/traceability/use-traceability"
import {
  TIMELINE_DOCUMENT_ROUTES,
  TIMELINE_KIND_LABELS,
  TIMELINE_ROUTE_KINDS,
} from "@/lib/audit-labels"

/** `/trazabilidad/:kind/:id` con kind pedido | recepcion | envio. */
export function TimelinePage() {
  const { kind: routeKind, id } = useParams()
  const kind = routeKind ? TIMELINE_ROUTE_KINDS[routeKind] : undefined
  const query = useTimeline(kind, id)

  if (!kind || !id) {
    return (
      <EmptyState
        title="Tipo de trazabilidad no válido."
        description="Podés consultar la línea de tiempo de un pedido, una recepción o un envío."
        action={
          <Button variant="outline" size="sm" asChild>
            <Link to="/trazabilidad">Ir a Trazabilidad</Link>
          </Button>
        }
      />
    )
  }

  const label = TIMELINE_KIND_LABELS[kind]
  return (
    <div className="flex flex-col gap-6">
      <Button variant="ghost" size="sm" asChild className="w-fit">
        <Link to={`${TIMELINE_DOCUMENT_ROUTES[kind]}/${encodeURIComponent(id)}`}>
          <ArrowLeft aria-hidden="true" />
          Volver al detalle
        </Link>
      </Button>
      <PageHeader
        title={`Línea de tiempo del ${label.toLowerCase()}`}
        description="Historial cronológico completo, del origen al estado actual."
      />
      <Card>
        <CardContent>
          {query.isPending ? (
            <div className="flex flex-col gap-4" aria-label="Cargando línea de tiempo">
              <Skeleton className="h-12 w-full" />
              <Skeleton className="h-12 w-full" />
              <Skeleton className="h-12 w-full" />
            </div>
          ) : query.isError ? (
            <QueryError
              title="No se pudo cargar la línea de tiempo."
              error={query.error}
              onRetry={() => void query.refetch()}
              retrying={query.isFetching}
            />
          ) : (
            <div className="flex flex-col gap-4">
              {query.data.total > query.data.events.length ? (
                <p
                  role="status"
                  className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900"
                >
                  Se muestran {query.data.events.length} de {query.data.total} eventos
                  {query.data.truncated ? ": se alcanzó el límite de carga." : "."}
                </p>
              ) : null}
              <TraceEventList
                events={query.data.events}
                label={`Línea de tiempo del ${label.toLowerCase()}`}
              />
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  )
}
