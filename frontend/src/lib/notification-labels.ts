import type {
  DeliveryStatus,
  NotificationChannel,
  NotificationEventType,
} from "@/types/notifications"

export const EVENT_TYPE_LABELS: Record<NotificationEventType, string> = {
  "receipt.confirmed": "Recepción confirmada",
  "receipt.discrepancy": "Discrepancia en recepción",
  "order.approved": "Pedido aprobado",
  "order.rejected": "Pedido rechazado",
  "order.picked": "Pedido preparado",
  "shipment.dispatched": "Envío despachado",
  "shipment.status_changed": "Cambio de estado del envío",
  "delivery.recorded": "Entrega registrada",
  "incident.opened": "Incidencia abierta",
  "incident.resolved": "Incidencia resuelta",
}

export const CHANNEL_LABELS: Record<NotificationChannel, string> = {
  in_app: "En la aplicación",
  email: "Correo electrónico",
}

export const DELIVERY_STATUS_LABELS: Record<DeliveryStatus, string> = {
  PENDING: "Pendiente",
  SENT: "Enviada",
  FAILED: "Fallida",
  SKIPPED: "Omitida",
}

export function eventLabel(eventType: string): string {
  return EVENT_TYPE_LABELS[eventType as NotificationEventType] ?? eventType
}

/** Ruta de detalle de la entidad asociada, o `null` si no existe pantalla para ella. */
export function entityPath(
  entityType: string | null | undefined,
  entityId: string | null | undefined
): string | null {
  if (!entityType || !entityId) return null
  const id = encodeURIComponent(entityId)
  switch (entityType) {
    case "receipt":
      return `/recepciones/${id}`
    case "order":
      return `/pedidos/${id}`
    case "operation_request":
      return `/solicitudes/${id}`
    case "picking_order":
      return `/preparacion/${id}`
    case "shipment":
      return `/envios/${id}`
    case "incident":
      return `/incidencias/${id}`
    default:
      return null
  }
}
