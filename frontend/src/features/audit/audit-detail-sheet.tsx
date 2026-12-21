import { ShieldCheck } from "lucide-react"
import { Link } from "react-router"

import { QueryError } from "@/components/data-states"
import { DetailList } from "@/components/detail-list"
import { ToneBadge } from "@/components/status-badge"
import { Button } from "@/components/ui/button"
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet"
import { Skeleton } from "@/components/ui/skeleton"
import { ChangesDiff } from "@/features/audit/changes-diff"
import { IntegrityResultAlert } from "@/features/audit/integrity-result"
import { useAuditAccess, useAuditEvent, useVerifyIntegrity } from "@/features/audit/use-audit"
import {
  AUDIT_ACTOR_TYPE_LABELS,
  AUDIT_OPERATION_LABELS,
  AUDIT_SOURCE_LABELS,
  entityPath,
} from "@/lib/audit-labels"
import { describeApiError } from "@/lib/api-errors"
import { formatDateTime } from "@/lib/format"
import type { AuditEvent } from "@/types/audit"

function EventDetail({
  event,
  entityLabel,
}: {
  event: AuditEvent
  entityLabel: (entityType: string) => string
}) {
  const access = useAuditAccess()
  const verify = useVerifyIntegrity()
  const target = entityPath(event.entity_type, event.entity_id)
  const history = `/auditoria?entidad=${encodeURIComponent(event.entity_type)}&id=${encodeURIComponent(event.entity_id)}`
  return (
    <div className="flex flex-col gap-6 px-4 pb-6">
      <DetailList
        items={[
          { label: "Fecha y hora", value: formatDateTime(event.occurred_at) },
          { label: "Operación", value: AUDIT_OPERATION_LABELS[event.operation] ?? event.operation },
          { label: "Evento", value: <span className="font-mono">{event.event_type}</span> },
          { label: "Entidad", value: entityLabel(event.entity_type) },
          {
            label: "Identificador de la entidad",
            value: <span className="font-mono text-xs break-all">{event.entity_id}</span>,
            wide: true,
          },
          {
            label: "Actor",
            value: event.actor?.full_name ?? event.actor_user_id,
          },
          {
            label: "Tipo de actor",
            value: AUDIT_ACTOR_TYPE_LABELS[event.actor_type] ?? event.actor_type,
          },
          { label: "Origen", value: AUDIT_SOURCE_LABELS[event.source] ?? event.source },
          { label: "Cliente", value: event.customer_name ?? event.customer_id },
          { label: "Dirección IP", value: event.ip_address },
          {
            label: "Solicitud",
            value: event.request_id && (
              <span className="font-mono text-xs">{event.request_id}</span>
            ),
          },
          {
            label: "Cambio de estado",
            value:
              event.status_to &&
              `${event.status_from ? `${event.status_from} → ` : ""}${event.status_to}`,
          },
        ]}
      />
      <div className="flex flex-wrap gap-2">
        <Button variant="outline" size="sm" asChild>
          <Link to={history}>Historial de la entidad</Link>
        </Button>
        {target && (
          <Button variant="outline" size="sm" asChild>
            <Link to={target}>Ver registro</Link>
          </Button>
        )}
        {access.canVerify && (
          <Button
            variant="outline"
            size="sm"
            disabled={verify.isPending}
            onClick={() =>
              verify.mutate({ entity_type: event.entity_type, entity_id: event.entity_id })
            }
          >
            <ShieldCheck aria-hidden="true" />
            {verify.isPending ? "Verificando…" : "Verificar integridad de la entidad"}
          </Button>
        )}
      </div>
      {verify.isError && (
        <div
          role="alert"
          className="rounded-md border border-destructive/30 p-3 text-sm text-destructive"
        >
          No se pudo verificar la integridad. {describeApiError(verify.error)}
        </div>
      )}
      {verify.data && <IntegrityResultAlert result={verify.data} scope="de esta entidad" />}
      <section className="flex flex-col gap-2" aria-label="Cambios">
        <h3 className="text-sm font-semibold">Cambios</h3>
        <ChangesDiff
          changes={event.changes}
          operation={event.operation}
          redacted={event.redacted_columns}
        />
      </section>
      <section className="flex flex-col gap-2" aria-label="Cadena de hash">
        <h3 className="text-sm font-semibold">Cadena de hash</h3>
        <DetailList
          items={[
            {
              label: "Hash anterior",
              value: event.prev_hash ? (
                <span className="font-mono text-xs break-all">{event.prev_hash}</span>
              ) : (
                <ToneBadge tone="neutral">Primer registro de la entidad</ToneBadge>
              ),
              wide: true,
            },
            {
              label: "Hash del registro",
              value: <span className="font-mono text-xs break-all">{event.row_hash}</span>,
              wide: true,
            },
            {
              label: "Identificador de auditoría",
              value: <span className="font-mono text-xs break-all">{event.audit_id}</span>,
              wide: true,
            },
          ]}
        />
      </section>
    </div>
  )
}

/** Detalle de un evento de auditoría en un panel lateral. */
export function AuditDetailSheet({
  auditId,
  onClose,
  entityLabel,
}: {
  auditId: string | null
  onClose: () => void
  entityLabel: (entityType: string) => string
}) {
  const query = useAuditEvent(auditId ?? undefined)
  return (
    <Sheet open={Boolean(auditId)} onOpenChange={(open) => !open && onClose()}>
      <SheetContent className="w-full overflow-y-auto sm:max-w-2xl">
        <SheetHeader>
          <SheetTitle>Detalle del evento de auditoría</SheetTitle>
          <SheetDescription>
            Registro inmutable generado en la misma transacción que el cambio.
          </SheetDescription>
        </SheetHeader>
        {query.isPending ? (
          <div className="px-4" aria-label="Cargando detalle">
            <Skeleton className="h-40 w-full" />
          </div>
        ) : query.isError ? (
          <div className="px-4">
            <QueryError
              title="No se pudo cargar el evento."
              error={query.error}
              onRetry={() => void query.refetch()}
              retrying={query.isFetching}
            />
          </div>
        ) : (
          <EventDetail key={query.data.audit_id} event={query.data} entityLabel={entityLabel} />
        )}
      </SheetContent>
    </Sheet>
  )
}
