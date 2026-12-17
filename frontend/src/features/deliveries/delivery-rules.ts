import type { Delivery, DeliveryItem } from "@/types/deliveries"
import type { ShipmentStatus } from "@/types/shipments"

/** Redondea a 3 decimales (las cantidades del contrato tienen hasta 3). */
export function round3(value: number): number {
  return Math.round(value * 1000) / 1000
}

export function toNumber(value: string | null | undefined): number {
  const parsed = Number(String(value ?? "").replace(",", "."))
  return Number.isFinite(parsed) ? parsed : 0
}

export function totalPending(items: readonly Pick<DeliveryItem, "pending_quantity">[]): number {
  return round3(items.reduce((sum, item) => sum + toNumber(item.pending_quantity), 0))
}

export function totalDelivered(items: readonly Pick<DeliveryItem, "delivered_quantity">[]): number {
  return round3(items.reduce((sum, item) => sum + toNumber(item.delivered_quantity), 0))
}

/** Estados de envío para los que existe historial de entregas que mostrar. */
export const DELIVERY_HISTORY_STATUSES: readonly ShipmentStatus[] = [
  "OUT_FOR_DELIVERY",
  "DELIVERED",
  "FAILED_DELIVERY",
  "RETURNED",
]

export interface DeliveryActions {
  record: boolean
  reschedule: boolean
}

/**
 * Acciones de entrega visibles. Ayuda visual: el backend vuelve a validar permisos, estado,
 * pendiente y máximo de intentos. Los usuarios de clientes nunca ven formularios de registro.
 */
export function deliveryActions(
  delivery: Pick<Delivery, "can_record" | "can_reschedule">,
  { canRecord, isCustomerUser }: { canRecord: boolean; isCustomerUser: boolean }
): DeliveryActions {
  const allowed = canRecord && !isCustomerUser
  return {
    record: allowed && delivery.can_record,
    reschedule: allowed && delivery.can_reschedule,
  }
}

/** Hoy como `YYYY-MM-DD` en hora local (valor mínimo de una reprogramación). */
export function todayIso(now: Date = new Date()): string {
  const month = String(now.getMonth() + 1).padStart(2, "0")
  const day = String(now.getDate()).padStart(2, "0")
  return `${now.getFullYear()}-${month}-${day}`
}
