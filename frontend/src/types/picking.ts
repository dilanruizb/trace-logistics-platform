/**
 * Contratos de preparación de pedidos (Etapa 5: `/picking-orders`, `/picking-differences`).
 * Cantidades como string decimal (`"12.000"`).
 */
import type { PageParams } from "@/types/api"
import type { AuditFields, UserRef } from "@/types/common"
import type { UnitOfMeasure } from "@/types/products"

export const PICKING_STATUSES = ["PENDING", "IN_PROGRESS", "COMPLETED", "CANCELLED"] as const
export type PickingStatus = (typeof PICKING_STATUSES)[number]

export const PICKING_LINE_STATUSES = ["PENDING", "PICKED", "SHORT", "PARTIAL", "CANCELLED"] as const
export type PickingLineStatus = (typeof PICKING_LINE_STATUSES)[number]

export const DIFFERENCE_REASONS = ["NOT_FOUND", "DAMAGED", "WRONG_QUANTITY", "OTHER"] as const
export type DifferenceReason = (typeof DIFFERENCE_REASONS)[number]

export interface PickingLine {
  id: string
  order_line_id: string
  product_id: string
  product_sku: string
  product_name: string
  unit_of_measure: UnitOfMeasure
  lot_id: string | null
  lot_code: string | null
  lot_expires_on: string | null
  serial_id: string | null
  serial_number: string | null
  /** Ubicación sugerida (la de la asignación de la reserva). */
  from_location_id: string
  from_location_code: string
  quantity_to_pick: string
  picked_quantity: string
  short_quantity: string
  status: PickingLineStatus
  difference_reason: DifferenceReason | null
  difference_notes: string | null
  picked_by: UserRef | null
  picked_at: string | null
  /** Orden de recorrido. */
  sequence: number
}

export interface PickingOrder extends AuditFields {
  id: string
  number: string
  order_id: string
  order_number: string
  customer_id: string
  customer_name: string
  warehouse_id: string
  warehouse_code: string
  staging_location_id: string
  staging_location_code: string
  status: PickingStatus
  assigned_to: UserRef | null
  started_at: string | null
  completed_at: string | null
  cancelled_reason: string | null
  lines: PickingLine[]
}

/** Filtros de `GET /picking-orders`. */
export interface PickingListParams extends PageParams {
  q?: string
  customer_id?: string
  warehouse_id?: string
  status?: PickingStatus
  assigned_to_me?: boolean
  order_id?: string
}

/** Cuerpo de `POST /picking-orders/{id}/lines/{line_id}/confirm`. */
export interface PickConfirmBody {
  /** 0..quantity_to_pick. */
  picked_quantity: string
  lot_id?: string | null
  serial_id?: string | null
  from_location_id?: string | null
  /** Obligatorio si se recoge menos de lo indicado. */
  difference_reason?: DifferenceReason | null
  difference_notes?: string | null
}

/** Diferencia de picking (`DPK-`), con referencias planas. */
export interface PickingDifference {
  id: string
  picking_order_id: string
  picking_number: string
  order_id: string
  order_number: string
  product_id: string
  product_sku: string
  product_name: string
  lot_id: string | null
  lot_code: string | null
  serial_id: string | null
  serial_number: string | null
  location_id: string
  location_code: string
  expected_quantity: string
  picked_quantity: string
  missing_quantity: string
  reason: DifferenceReason
  notes: string | null
  reported_by: UserRef | null
  reported_at: string
  reviewed: boolean
  reviewed_by: UserRef | null
  reviewed_at: string | null
  review_notes: string | null
}

/** Filtros de `GET /picking-differences`. */
export interface PickingDifferenceListParams extends PageParams {
  customer_id?: string
  warehouse_id?: string
  order_id?: string
  reviewed?: boolean
}
