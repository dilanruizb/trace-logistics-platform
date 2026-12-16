import type { PageParams } from "@/types/api"
import type { AuditFields, UserRef } from "@/types/common"

export const TRANSFER_STATUSES = ["IN_TRANSIT", "RECEIVED", "CANCELLED"] as const
export type TransferStatus = (typeof TRANSFER_STATUSES)[number]

export interface TransferLine {
  id: string
  product_id: string
  product_sku: string
  product_name: string
  lot_id: string | null
  lot_code: string | null
  serial_id: string | null
  serial_number: string | null
  from_location_id: string
  from_location_code: string
  quantity: string
}

/** Transferencia entre depósitos (`/inventory/transfers`). */
export interface Transfer extends AuditFields {
  id: string
  number: string
  customer_id: string
  customer_name: string
  from_warehouse_id: string
  from_warehouse_code: string
  to_warehouse_id: string
  to_warehouse_code: string
  to_location_id: string
  to_location_code: string
  status: TransferStatus
  notes: string | null
  dispatched_at: string
  dispatched_by: UserRef | null
  received_at: string | null
  received_by: UserRef | null
  lines: TransferLine[]
}

/** Filtros de `GET /inventory/transfers`. */
export interface TransferListParams extends PageParams {
  customer_id?: string
  warehouse_id?: string
  status?: TransferStatus
}

export interface TransferLineCreate {
  product_id: string
  lot_id?: string | null
  serial_id?: string | null
  from_location_id: string
  quantity: string
}

/** Cuerpo de `POST /inventory/transfers` (despacha). */
export interface TransferCreate {
  customer_id?: string
  to_location_id: string
  notes?: string | null
  lines: TransferLineCreate[]
}

/** Cuerpo de `POST /inventory/transfers/{id}/receive`. */
export interface TransferReceive {
  location_id?: string
}

/** Cuerpo de `POST /inventory/transfers/{id}/cancel`. */
export interface TransferCancel {
  reason: string
}
