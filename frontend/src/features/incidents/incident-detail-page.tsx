import {
  ArrowLeft,
  CircleCheck,
  Flag,
  RotateCcw,
  Search,
  UserCheck,
  Wrench,
  Lock,
  Undo2,
  TriangleAlert,
} from "lucide-react"
import { useState } from "react"
import { Link, useLocation, useParams } from "react-router"

import { EmptyState, QueryError } from "@/components/data-states"
import { DetailList } from "@/components/detail-list"
import { IncidentPriorityBadge, IncidentStatusBadge } from "@/components/incident-badges"
import { ReasonDialog, type ReasonRequest } from "@/components/reason-dialog"
import { ConfirmDialog, type ConfirmRequest } from "@/components/confirm-dialog"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { IncidentComments } from "@/features/incidents/incident-comments"
import { IncidentEvidences } from "@/features/incidents/incident-evidences"
import {
  AssignIncidentDialog,
  PriorityDialog,
  ResolveIncidentDialog,
} from "@/features/incidents/incident-action-dialogs"
import { IncidentTimeline } from "@/features/incidents/incident-timeline"
import type { EvidenceFailureState } from "@/features/incidents/new-incident-page"
import {
  useCloseIncident,
  useIncident,
  useIncidentAccess,
  useIncidentTimeline,
  useReopenIncident,
  useTransitionIncident,
} from "@/features/incidents/use-incidents"
import { formatDateTime } from "@/lib/format"
import {
  COMPENSATION_REFERENCE_LABELS,
  INCIDENT_RELATED_LABELS,
  INCIDENT_RESULT_LABELS,
  relatedPath,
} from "@/lib/incident-labels"
import { formatQuantity } from "@/lib/quantity"
import type { IncidentDetail, IncidentResolution } from "@/types/incidents"

function ResolutionCard({ resolution }: { resolution: IncidentResolution }) {
  return (
    <div className="flex flex-col gap-3 rounded-md border p-3">
      <DetailList
        items={[
          { label: "Causa", value: resolution.cause, wide: true },
          { label: "Acción correctiva", value: resolution.corrective_action, wide: true },
          {
            label: "Resultado",
            value: INCIDENT_RESULT_LABELS[resolution.result] ?? resolution.result,
          },
          {
            label: "Registro compensatorio",
            value: resolution.compensation_reference_type
              ? `${COMPENSATION_REFERENCE_LABELS[resolution.compensation_reference_type] ?? resolution.compensation_reference_type} ${resolution.compensation_reference_id ?? ""}`.trim()
              : null,
          },
          { label: "Resuelta por", value: resolution.resolved_by?.full_name },
          { label: "Fecha de resolución", value: formatDateTime(resolution.resolved_at) },
          { label: "Notas", value: resolution.notes, wide: true },
          ...(resolution.closure
            ? [
                {
                  label: "Cierre",
                  value: `${formatDateTime(resolution.closure.closed_at)}${resolution.closure.approved_by ? ` · ${resolution.closure.approved_by.full_name}` : ""}`,
                },
                { label: "Notas del cierre", value: resolution.closure.notes },
              ]
            : []),
        ]}
      />
    </div>
  )
}

/** `/incidencias/:incidentId`: datos, operación relacionada, línea de tiempo, comentarios y acciones. */
export function IncidentDetailPage() {
  const { incidentId = "" } = useParams()
  const location = useLocation()
  const access = useIncidentAccess()
  const { data, error, isPending, isError, isFetching, refetch } = useIncident(incidentId)
  const timeline = useIncidentTimeline(incidentId)
  const transition = useTransitionIncident(incidentId)
  const close = useCloseIncident(incidentId)
  const reopen = useReopenIncident(incidentId)
  const [assigning, setAssigning] = useState(false)
  const [resolving, setResolving] = useState(false)
  const [prioritizing, setPrioritizing] = useState(false)
  const [confirm, setConfirm] = useState<ConfirmRequest | null>(null)
  const [reason, setReason] = useState<ReasonRequest | null>(null)

  const back = (
    <Button variant="ghost" size="sm" asChild className="w-fit">
      <Link to="/incidencias">
        <ArrowLeft aria-hidden="true" />
        Incidencias
      </Link>
    </Button>
  )

  if (isPending) {
    return (
      <div className="flex flex-col gap-6">
        {back}
        <span role="status" className="sr-only">
          Cargando incidencia…
        </span>
        <Skeleton className="h-8 w-64" />
        <Skeleton className="h-48 w-full" />
      </div>
    )
  }
  if (isError) {
    return (
      <div className="flex flex-col gap-6">
        {back}
        <QueryError
          title="No se pudo cargar la incidencia."
          error={error}
          onRetry={() => void refetch()}
          retrying={isFetching}
        />
      </div>
    )
  }

  const incident: IncidentDetail = data
  // Las acciones las decide el backend (`available_actions`); los clientes nunca tienen controles.
  const actionable = access.canManage || access.canApproveClosure || access.canReopen
  const has = (action: string) => actionable && incident.available_actions.includes(action)
  const failures = (location.state as EvidenceFailureState | null)?.evidenceFailures ?? []
  const related = incident.related
  const relatedLink = related
    ? relatedPath(related.type, related.id, { isExternal: access.isExternal })
    : null
  const relatedText = related
    ? `${INCIDENT_RELATED_LABELS[related.type] ?? related.type}${related.number ? ` ${related.number}` : ""}${related.label ? ` · ${related.label}` : ""}`
    : null
  const editable = incident.status !== "CLOSED"
  const productText = incident.product_id
    ? [incident.product_sku, incident.product_name].filter(Boolean).join(" · ") ||
      incident.product_id
    : null

  const goTo = (status: "IN_ANALYSIS" | "IN_RESOLUTION", title: string, description: string) =>
    setConfirm({
      title,
      description,
      confirmLabel: "Confirmar",
      onConfirm: () => transition.mutateAsync({ status }),
    })

  return (
    <div className="flex flex-col gap-6">
      {back}
      <div className="flex flex-col gap-3 lg:flex-row lg:items-end lg:justify-between">
        <div className="flex min-w-0 flex-col gap-1">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="font-mono text-2xl font-semibold tracking-tight">{incident.number}</h1>
            <IncidentStatusBadge status={incident.status} />
            <IncidentPriorityBadge priority={incident.priority} />
          </div>
          <p className="text-sm text-muted-foreground">
            {incident.title} · {incident.type.name} · {incident.customer_name}
          </p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          {(has("assign") || has("reassign")) && (
            <Button variant="outline" onClick={() => setAssigning(true)}>
              <UserCheck aria-hidden="true" />
              {has("reassign") ? "Reasignar" : "Asignar"}
            </Button>
          )}
          {has("analyze") && (
            <Button
              variant="outline"
              onClick={() =>
                goTo(
                  "IN_ANALYSIS",
                  `¿Pasar ${incident.number} a análisis?`,
                  "La incidencia queda en análisis."
                )
              }
            >
              <Search aria-hidden="true" />
              Pasar a análisis
            </Button>
          )}
          {has("start_resolution") && (
            <Button
              variant="outline"
              onClick={() =>
                goTo(
                  "IN_RESOLUTION",
                  `¿Iniciar la resolución de ${incident.number}?`,
                  "Hace falta un responsable asignado."
                )
              }
            >
              <Wrench aria-hidden="true" />
              Iniciar resolución
            </Button>
          )}
          {has("back_to_analysis") && (
            <Button
              variant="outline"
              onClick={() =>
                setReason({
                  title: `¿Volver ${incident.number} a análisis?`,
                  description: "Indicá el motivo: queda en el historial.",
                  confirmLabel: "Volver a análisis",
                  label: "Comentario",
                  fieldName: "comment",
                  maxLength: 1000,
                  onConfirm: (text) =>
                    transition.mutateAsync({ status: "IN_ANALYSIS", comment: text }),
                })
              }
            >
              <Undo2 aria-hidden="true" />
              Volver a análisis
            </Button>
          )}
          {has("resolve") && (
            <Button onClick={() => setResolving(true)}>
              <CircleCheck aria-hidden="true" />
              Resolver
            </Button>
          )}
          {has("close") && (
            <Button
              onClick={() =>
                setReason({
                  title: `¿Cerrar ${incident.number}?`,
                  description:
                    "Una incidencia cerrada ya no admite cambios (solo reabrirla con un motivo).",
                  confirmLabel: "Cerrar incidencia",
                  label: "Notas del cierre (opcional)",
                  required: false,
                  fieldName: "notes",
                  maxLength: 1000,
                  onConfirm: (text) => close.mutateAsync(text),
                })
              }
            >
              <Lock aria-hidden="true" />
              Cerrar
            </Button>
          )}
          {has("reopen") && (
            <Button
              variant="outline"
              onClick={() =>
                setReason({
                  title: `¿Reabrir ${incident.number}?`,
                  description: "La incidencia vuelve a estar abierta. El motivo queda registrado.",
                  confirmLabel: "Reabrir",
                  maxLength: 500,
                  onConfirm: (text) => reopen.mutateAsync(text ?? ""),
                })
              }
            >
              <RotateCcw aria-hidden="true" />
              Reabrir
            </Button>
          )}
          {has("change_priority") && (
            <Button variant="outline" onClick={() => setPrioritizing(true)}>
              <Flag aria-hidden="true" />
              Cambiar prioridad
            </Button>
          )}
        </div>
      </div>

      {failures.length > 0 && (
        <Alert variant="destructive">
          <TriangleAlert aria-hidden="true" />
          <AlertTitle>La incidencia se creó, pero algunas evidencias no se subieron</AlertTitle>
          <AlertDescription>
            {failures.join(", ")}. Podés volver a adjuntarlas desde la sección de evidencias.
          </AlertDescription>
        </Alert>
      )}

      <Card className="gap-4">
        <CardHeader>
          <CardTitle className="text-base">Datos de la incidencia</CardTitle>
        </CardHeader>
        <CardContent>
          <DetailList
            items={[
              { label: "Tipo", value: incident.type.name },
              { label: "Cliente", value: incident.customer_name },
              { label: "Depósito", value: incident.warehouse_code },
              {
                label: "Responsable",
                value: incident.assignee?.full_name ?? "Sin asignar",
              },
              {
                label: "Reportada por",
                value: incident.reporter
                  ? `${incident.reporter.full_name}${incident.reporter_is_customer ? " (cliente)" : ""}`
                  : null,
              },
              { label: "Fecha del hecho", value: formatDateTime(incident.occurred_at) },
              {
                label: "Operación relacionada",
                value: relatedText ? (
                  relatedLink ? (
                    <Link to={relatedLink} className="hover:underline">
                      {relatedText}
                    </Link>
                  ) : (
                    relatedText
                  )
                ) : null,
              },
              { label: "Producto", value: productText },
              { label: "Lote", value: incident.lot_code ?? incident.lot_id },
              { label: "Serie", value: incident.serial_number ?? incident.serial_id },
              {
                label: "Cantidad",
                value: incident.quantity ? formatQuantity(incident.quantity) : null,
              },
              { label: "Veces reabierta", value: String(incident.reopened_count) },
              { label: "Reportada", value: formatDateTime(incident.created_at) },
              { label: "Resuelta", value: formatDateTime(incident.resolved_at) },
              { label: "Cerrada", value: formatDateTime(incident.closed_at) },
              { label: "Descripción", value: incident.description, wide: true },
            ]}
          />
        </CardContent>
      </Card>

      <Card className="gap-4">
        <CardHeader>
          <CardTitle className="text-base">Resolución</CardTitle>
        </CardHeader>
        <CardContent>
          {incident.resolutions.length === 0 ? (
            <EmptyState title="Todavía no tiene una resolución registrada." />
          ) : (
            <div className="flex flex-col gap-3" role="list" aria-label="Resoluciones">
              {[...incident.resolutions]
                .sort((a, b) => b.resolved_at.localeCompare(a.resolved_at))
                .map((resolution) => (
                  <div key={resolution.id} role="listitem">
                    <ResolutionCard resolution={resolution} />
                  </div>
                ))}
            </div>
          )}
        </CardContent>
      </Card>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card className="gap-4">
          <CardHeader>
            <CardTitle className="text-base">Línea de tiempo</CardTitle>
          </CardHeader>
          <CardContent>
            {timeline.isPending ? (
              <Skeleton className="h-24 w-full" aria-label="Cargando línea de tiempo" />
            ) : timeline.isError ? (
              <QueryError
                title="No se pudo cargar la línea de tiempo."
                error={timeline.error}
                onRetry={() => void timeline.refetch()}
                retrying={timeline.isFetching}
              />
            ) : (
              <IncidentTimeline events={timeline.data} showInternal={!access.isExternal} />
            )}
          </CardContent>
        </Card>
        <Card className="gap-4">
          <CardHeader>
            <CardTitle className="text-base">Comentarios</CardTitle>
          </CardHeader>
          <CardContent>
            <IncidentComments
              incidentId={incident.id}
              isExternal={access.isExternal}
              canComment={access.canCreate}
            />
          </CardContent>
        </Card>
      </div>

      <Card className="gap-4">
        <CardHeader>
          <CardTitle className="text-base">Evidencias</CardTitle>
        </CardHeader>
        <CardContent>
          <IncidentEvidences
            incidentId={incident.id}
            evidences={incident.evidences}
            canVoid={access.canManage}
            canUpload={access.canCreate && editable}
          />
        </CardContent>
      </Card>

      <AssignIncidentDialog incident={incident} open={assigning} onOpenChange={setAssigning} />
      <ResolveIncidentDialog incident={incident} open={resolving} onOpenChange={setResolving} />
      <PriorityDialog incident={incident} open={prioritizing} onOpenChange={setPrioritizing} />
      <ConfirmDialog request={confirm} onClose={() => setConfirm(null)} />
      <ReasonDialog request={reason} onClose={() => setReason(null)} />
    </div>
  )
}
