/**
 * Contratos de pedidos y disponibilidad (Etapa 5: `/orders`, `/availability`).
 * Cantidades como string decimal (`"12.000"`).
 */
import type { PageParams } from "@/types/api"
import type { AuditFields, UserRef } from "@/types/common"
import type { TrackingType, UnitOfMeasure } from "@/types/products"
import type { Destination, Priority } from "@/types/requests"

export const ORDER_TYPES = ["DISPATCH", "PICKUP"] as const
export type OrderType = (typeof ORDER_TYPES)[number]

export const ORDER_STATUSES = [
  "BACKORDERED",
  "PARTIALLY_RESERVED",
  "RESERVED",
  "IN_PICKING",
  "PARTIALLY_PICKED",
  "PICKED",
  "PARTIALLY_SHIPPED",
  "SHIPPED",
  "CANCELLED",
] as const
export type OrderStatus = (typeof ORDER_STATUSES)[number]

export interface OrderLine {
  id: string
  product_id: string
  product_sku: string
  product_name: string
  unit_of_measure: UnitOfMeasure
  tracking_type: TrackingType
  /** Lote pedido explícitamente. */
  lot_id: string | null
  lot_code: string | null
  requested_quantity: string
  approved_quantity: string
  /** Reservado activo aún sin preparar. */
  reserved_quantity: string
  picked_quantity: string
  /** Despachado (envíos confirmados). */
  shipped_quantity: string
  /** Devuelto de lo despachado. */
  returned_quantity: string
  /** Faltante aceptado. */
  short_quantity: string
  /** approved − picked − short. */
  pending_quantity: string
  reservation_id: string | null
}

/** Referencia a una orden de preparación del pedido. */
export interface OrderPickingRef {
  id: string
  number: string
  status: string
}

/** Referencia a un envío del pedido. */
export interface OrderShipmentRef {
  id: string
  number: string
  tracking_code: string
  status: string
}

export interface Order extends AuditFields {
  id: string
  number: string
  request_id: string
  request_number: string
  customer_id: string
  customer_name: string
  order_type: OrderType
  warehouse_id: string
  warehouse_code: string
  priority: Priority
  required_date: string | null
  destination: Destination | null
  status: OrderStatus
  notes: string | null
  lines: OrderLine[]
  picking_orders: OrderPickingRef[]
  shipments: OrderShipmentRef[]
  ready_for_dispatch: boolean
  cancelled_reason: string | null
}

/** Línea que `POST /orders/{id}/allocate` no pudo reservar (p. ej. producto inactivo). */
export interface AllocationSkip {
  line_id: string
  code: string
  message: string
}

/** Respuesta de `POST /orders/{id}/allocate`: el pedido más las líneas omitidas. */
export interface AllocateResult extends Order {
  /** Vacío si no se omitió nada. */
  skipped: AllocationSkip[]
}

/** Filtros de `GET /orders`. */
export interface OrderListParams extends PageParams {
  q?: string
  customer_id?: string
  warehouse_id?: string
  status?: OrderStatus
  order_type?: OrderType
  priority?: Priority
  date_from?: string
  date_to?: string
}

/** Elemento de `GET /orders/{id}/history` (tabla `order_events`, inmutable). */
export interface OrderEvent {
  id: string
  event_type: string
  from_status: string | null
  to_status: string | null
  actor: UserRef | null
  notes: string | null
  data: Record<string, unknown> | null
  created_at: string
}

export interface ReadinessCheck {
  code: string
  ok: boolean
  message: string
}

/** `GET /orders/{id}/dispatch-readiness`. */
export interface DispatchReadiness {
  ready: boolean
  checks: ReadinessCheck[]
}

/** Cuerpo de `POST /orders/{id}/close-short`. Sin `lines` = todo lo pendiente sin reservar. */
export interface CloseShortBody {
  reason: string
  lines?: { line_id: string; quantity: string }[]
}

/** Cuerpo de `POST /orders/{id}/cancel`. */
export interface OrderCancelBody {
  reason: string
}

/** Cuerpo de `POST /orders/{id}/picking-orders`. */
export interface PickingOrderCreate {
  /** Ubicación SPECIAL DISPATCH activa del depósito, no bloqueada para entrada. */
  staging_location_id: string
  assigned_to_id?: string | null
  line_ids?: string[]
}

export interface AvailabilityLot {
  lot_id: string
  lot_code: string
  expires_on: string | null
  available_quantity: string
}

/** Elemento de `GET /availability` (por producto). */
export interface ProductAvailability {
  product_id: string
  product_sku: string
  product_name: string
  unit_of_measure: UnitOfMeasure
  available_quantity: string
  excluded_outbound_blocked: string
  excluded_expired: string
  excluded_not_active_lot: string
  /** Libre pero ya en ubicaciones de despacho (preparado o en staging): no se reserva para pedidos. */
  excluded_dispatch_staging: string
  lots: AvailabilityLot[]
}

/** Parámetros de `GET /availability`. */
export interface AvailabilityParams {
  customer_id: string
  warehouse_id: string
  product_ids: string[]
  lot_id?: string | null
}
