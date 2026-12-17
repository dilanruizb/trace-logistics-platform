import type { OrderStatus, OrderType } from "@/types/orders"
import type { DifferenceReason, PickingLineStatus, PickingStatus } from "@/types/picking"
import type { ApprovalDecision, Priority, RequestStatus, RequestType } from "@/types/requests"

export const REQUEST_TYPE_LABELS: Record<RequestType, string> = {
  DISPATCH: "Despacho",
  PICKUP: "Retiro en depósito",
  INBOUND: "Ingreso de mercadería",
}

export const REQUEST_TYPE_DESCRIPTIONS: Record<RequestType, string> = {
  DISPATCH: "Envío de mercadería a una dirección.",
  PICKUP: "El cliente o un tercero retira la mercadería en el depósito.",
  INBOUND: "Ingreso de mercadería: al aprobarse genera una orden de recepción.",
}

export const PRIORITY_LABELS: Record<Priority, string> = {
  LOW: "Baja",
  NORMAL: "Normal",
  HIGH: "Alta",
  URGENT: "Urgente",
}

export const REQUEST_STATUS_LABELS: Record<RequestStatus, string> = {
  DRAFT: "Borrador",
  SUBMITTED: "Pendiente de aprobación",
  APPROVED: "Aprobada",
  CONVERTED: "Convertida",
  REJECTED: "Rechazada",
  CANCELLED: "Cancelada",
}

export const APPROVAL_DECISION_LABELS: Record<ApprovalDecision, string> = {
  APPROVED: "Aprobó",
  REJECTED: "Rechazó",
  AUTO_APPROVED: "Aprobación automática",
}

export const ORDER_TYPE_LABELS: Record<OrderType, string> = {
  DISPATCH: "Despacho",
  PICKUP: "Retiro en depósito",
}

export const ORDER_STATUS_LABELS: Record<OrderStatus, string> = {
  BACKORDERED: "Sin stock reservado",
  PARTIALLY_RESERVED: "Reservado parcial",
  RESERVED: "Reservado",
  IN_PICKING: "En preparación",
  PARTIALLY_PICKED: "Preparado parcial",
  PICKED: "Preparado",
  PARTIALLY_SHIPPED: "Despachado parcial",
  SHIPPED: "Despachado",
  CANCELLED: "Cancelado",
}

export const PICKING_STATUS_LABELS: Record<PickingStatus, string> = {
  PENDING: "Pendiente",
  IN_PROGRESS: "En curso",
  COMPLETED: "Completada",
  CANCELLED: "Cancelada",
}

export const PICKING_LINE_STATUS_LABELS: Record<PickingLineStatus, string> = {
  PENDING: "Por recoger",
  PICKED: "Recogida",
  SHORT: "Faltante",
  PARTIAL: "Parcial",
  CANCELLED: "Cancelada",
}

export const DIFFERENCE_REASON_LABELS: Record<DifferenceReason, string> = {
  NOT_FOUND: "No se encontró",
  DAMAGED: "Dañada",
  WRONG_QUANTITY: "Cantidad distinta",
  OTHER: "Otro motivo",
}

/** Eventos conocidos del historial de pedidos (los desconocidos se muestran tal cual). */
const ORDER_EVENT_LABELS: Record<string, string> = {
  created: "Pedido creado",
  allocated: "Stock reservado",
  reserved: "Stock reservado",
  allocation: "Stock reservado",
  status_changed: "Cambio de estado",
  short_closed: "Faltante cerrado",
  closed_short: "Faltante cerrado",
  cancelled: "Pedido cancelado",
  picking_created: "Orden de preparación creada",
  picking_started: "Preparación iniciada",
  picking_line_confirmed: "Línea preparada",
  picking_completed: "Preparación completada",
  picking_cancelled: "Preparación cancelada",
  picking_difference: "Diferencia de picking",
}

/** Etiqueta de un evento del historial (`order.created`, `CREATED`, `created` ⇒ "Pedido creado"). */
export function orderEventLabel(eventType: string): string {
  const key = eventType
    .toLowerCase()
    .replace(/^order[._]/, "")
    .replace(/\./g, "_")
  return ORDER_EVENT_LABELS[key] ?? eventType
}

/** Etiqueta de un estado de pedido que llega como texto libre (historial). */
export function orderStatusLabel(status: string | null): string {
  if (!status) return "—"
  return ORDER_STATUS_LABELS[status as OrderStatus] ?? status
}
