import type {
  CompensationReferenceType,
  IncidentEventType,
  IncidentEvidenceType,
  IncidentPriority,
  IncidentRelatedType,
  IncidentResult,
  IncidentStatus,
} from "@/types/incidents"

export const INCIDENT_STATUS_LABELS: Record<IncidentStatus, string> = {
  OPEN: "Abierta",
  IN_ANALYSIS: "En análisis",
  ASSIGNED: "Asignada",
  IN_RESOLUTION: "En resolución",
  RESOLVED: "Resuelta",
  CLOSED: "Cerrada",
  REOPENED: "Reabierta",
}

export const INCIDENT_PRIORITY_LABELS: Record<IncidentPriority, string> = {
  LOW: "Baja",
  NORMAL: "Normal",
  HIGH: "Alta",
  CRITICAL: "Crítica",
}

export const INCIDENT_RELATED_LABELS: Record<IncidentRelatedType, string> = {
  RECEIPT_ORDER: "Orden de recepción",
  RECEIPT: "Recepción",
  RECEIPT_DISCREPANCY: "Discrepancia de recepción",
  ORDER: "Pedido",
  PICKING_ORDER: "Orden de preparación",
  SHIPMENT: "Envío",
  DELIVERY_ATTEMPT: "Intento de entrega",
  DISPATCH: "Despacho",
}

export const INCIDENT_RESULT_LABELS: Record<IncidentResult, string> = {
  CORRECTED: "Corregida",
  COMPENSATED: "Compensada",
  NO_ACTION_REQUIRED: "Sin acción requerida",
  CLIENT_NOTIFIED: "Cliente notificado",
  CLAIM_FILED: "Reclamo presentado",
  OTHER: "Otro",
}

export const COMPENSATION_REFERENCE_LABELS: Record<CompensationReferenceType, string> = {
  INVENTORY_MOVEMENT: "Movimiento de inventario",
  RECEIPT: "Recepción",
  SHIPMENT: "Envío",
  DELIVERY_ATTEMPT: "Intento de entrega",
  ORDER: "Pedido",
}

export const INCIDENT_EVIDENCE_TYPE_LABELS: Record<IncidentEvidenceType, string> = {
  PHOTO: "Foto",
  DOCUMENT: "Documento",
}

export const INCIDENT_EVENT_LABELS: Record<IncidentEventType, string> = {
  CREATED: "Incidencia reportada",
  STATUS_CHANGED: "Cambio de estado",
  ASSIGNED: "Asignada",
  REASSIGNED: "Reasignada",
  PRIORITY_CHANGED: "Cambio de prioridad",
  COMMENT_ADDED: "Comentario agregado",
  EVIDENCE_ADDED: "Evidencia agregada",
  EVIDENCE_VOIDED: "Evidencia anulada",
  RESOLVED: "Resuelta",
  CLOSED: "Cerrada",
  REOPENED: "Reabierta",
}

/** Estados en los que la incidencia sigue abierta (no resuelta ni cerrada). */
export const OPEN_INCIDENT_STATUSES: readonly IncidentStatus[] = [
  "OPEN",
  "IN_ANALYSIS",
  "ASSIGNED",
  "IN_RESOLUTION",
  "REOPENED",
]

/** Ruta de la pantalla de la operación relacionada, o `null` si no tiene pantalla propia. */
export function relatedPath(
  type: IncidentRelatedType,
  id: string,
  options: { isExternal: boolean }
): string | null {
  const encoded = encodeURIComponent(id)
  switch (type) {
    case "ORDER":
      return `/pedidos/${encoded}`
    case "SHIPMENT":
      return `/envios/${encoded}`
    case "RECEIPT":
      return `/recepciones/${encoded}`
    case "RECEIPT_ORDER":
      return `/ordenes-recepcion/${encoded}`
    case "PICKING_ORDER":
      return options.isExternal ? null : `/preparacion/${encoded}`
    case "DISPATCH":
      return options.isExternal ? null : `/despachos/${encoded}`
    default:
      return null
  }
}

/** URL del alta de incidencias con la operación relacionada precargada (query string). */
export function reportIncidentUrl(related: {
  type: IncidentRelatedType
  id: string
  number?: string | null
  customerId?: string | null
}): string {
  const params = new URLSearchParams()
  if (related.customerId) params.set("cliente", related.customerId)
  params.set("tipo", related.type)
  params.set("id", related.id)
  if (related.number) params.set("numero", related.number)
  return `/incidencias/nueva?${params.toString()}`
}
