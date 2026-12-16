import type { PageParams } from "@/types/api"
import type { UserRef } from "@/types/common"

export const DISCREPANCY_TYPES = ["SHORTAGE", "OVERAGE", "DAMAGED", "UNEXPECTED_PRODUCT"] as const
export type DiscrepancyType = (typeof DISCREPANCY_TYPES)[number]

export const DISCREPANCY_STATUSES = ["OPEN", "RESOLVED"] as const
export type DiscrepancyStatus = (typeof DISCREPANCY_STATUSES)[number]

export const DISCREPANCY_RESOLUTIONS = [
  "RELEASE_TO_AVAILABLE",
  "KEEP_BLOCKED",
  "RETURN_TO_SUPPLIER",
  "WRITE_OFF",
  "ACCEPT_SHORTAGE",
] as const
export type DiscrepancyResolution = (typeof DISCREPANCY_RESOLUTIONS)[number]

/** `GET /discrepancies` (elementos). */
export interface Discrepancy {
  id: string
  number: string
  receipt_order_id: string
  receipt_order_number: string
  receipt_id: string | null
  receipt_number: string | null
  customer_id: string
  customer_name: string
  warehouse_id: string
  product_id: string
  product_sku: string
  product_name: string
  lot_id: string | null
  lot_code: string | null
  serial_id: string | null
  serial_number: string | null
  discrepancy_type: DiscrepancyType
  quantity: string
  held_status: "INSPECTION" | "BLOCKED" | null
  location_id: string | null
  location_code: string | null
  status: DiscrepancyStatus
  resolution: DiscrepancyResolution | null
  resolution_notes: string | null
  resolved_at: string | null
  resolved_by: UserRef | null
  created_at: string
}

/** Filtros de `GET /discrepancies`. */
export interface DiscrepancyListParams extends PageParams {
  customer_id?: string
  warehouse_id?: string
  receipt_order_id?: string
  status?: DiscrepancyStatus
  discrepancy_type?: DiscrepancyType
}

/** Cuerpo de `POST /discrepancies/{id}/resolve`. */
export interface DiscrepancyResolve {
  resolution: DiscrepancyResolution
  /** 5 a 500 caracteres. */
  notes: string
}
