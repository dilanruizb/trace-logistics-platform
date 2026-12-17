import type { PageParams } from "@/types/api"
import type { AuditFields } from "@/types/common"

export const RESERVATION_STATUSES = ["ACTIVE", "RELEASED", "CONSUMED"] as const
export type ReservationStatus = (typeof RESERVATION_STATUSES)[number]

export interface ReservationAllocation {
  balance_id: string
  location_id: string
  location_code: string
  lot_id: string | null
  lot_code: string | null
  serial_id: string | null
  serial_number: string | null
  quantity: string
}

/**
 * `reference_type` de las reservas que crea un pedido (`reference_id` = id de la línea del pedido).
 * Esas reservas las gestiona el pedido: no se liberan ni consumen desde `/inventory/reservations`.
 */
export const ORDER_LINE_REFERENCE = "order_line"

/** Reserva de existencia (`/inventory/reservations`). */
export interface Reservation extends AuditFields {
  id: string
  number: string
  customer_id: string
  customer_name: string
  product_id: string
  product_sku: string
  product_name: string
  warehouse_id: string
  warehouse_code: string
  lot_id: string | null
  lot_code: string | null
  quantity: string
  status: ReservationStatus
  reference_type: string
  reference_id: string
  /** Solo si `reference_type` es `order_line`. */
  order_id?: string | null
  order_number?: string | null
  notes: string | null
  allocations: ReservationAllocation[]
  released_at: string | null
  consumed_at: string | null
}

/** Filtros de `GET /inventory/reservations`. */
export interface ReservationListParams extends PageParams {
  customer_id?: string
  warehouse_id?: string
  product_id?: string
  status?: ReservationStatus
  reference_type?: string
  reference_id?: string
}

/** Cuerpo de `POST /inventory/reservations`. */
export interface ReservationCreate {
  customer_id?: string
  product_id: string
  warehouse_id: string
  quantity: string
  lot_id?: string | null
  /** `^[a-z_]{2,30}$`, p. ej. `"manual"`, `"order"`. */
  reference_type: string
  /** Hasta 64 caracteres. */
  reference_id: string
  notes?: string | null
}

/** Cuerpo de `POST /inventory/reservations/{id}/release` y `/consume`. */
export interface ReservationAction {
  reason?: string | null
}
