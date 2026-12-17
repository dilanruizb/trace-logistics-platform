import type { PageParams } from "@/types/api"
import type { UserRef } from "@/types/common"
import type { UnitOfMeasure } from "@/types/products"

export const STOCK_STATUSES = ["AVAILABLE", "BLOCKED", "INSPECTION", "IN_TRANSIT"] as const
export type StockStatus = (typeof STOCK_STATUSES)[number]

/** Estados admitidos por los ajustes. */
export const ADJUSTABLE_STATUSES = ["AVAILABLE", "BLOCKED", "INSPECTION"] as const
export type AdjustableStatus = (typeof ADJUSTABLE_STATUSES)[number]

/** Saldo por cliente + producto + ubicación + lote + serie + estado. Cantidades string decimal. */
export interface InventoryBalance {
  id: string
  customer_id: string
  customer_name: string
  product_id: string
  product_sku: string
  product_name: string
  unit_of_measure: UnitOfMeasure
  warehouse_id: string
  warehouse_code: string
  location_id: string
  /** `full_code` de la ubicación. */
  location_code: string
  lot_id: string | null
  lot_code: string | null
  lot_expires_on: string | null
  serial_id: string | null
  serial_number: string | null
  stock_status: StockStatus
  quantity: string
  reserved_quantity: string
  /** AVAILABLE: quantity − reserved; resto `"0.000"`. */
  available_quantity: string
  updated_at: string
}

/** Filtros de `GET /inventory/balances`. */
export interface BalanceListParams extends PageParams {
  customer_id?: string
  warehouse_id?: string
  location_id?: string
  product_id?: string
  lot_id?: string
  serial_id?: string
  stock_status?: StockStatus
  q?: string
  include_zero?: boolean
}

/** Elemento de `GET /inventory/summary` (cliente + producto + depósito). */
export interface InventorySummary {
  customer_id: string
  customer_name: string
  product_id: string
  product_sku: string
  product_name: string
  unit_of_measure: UnitOfMeasure
  warehouse_id: string
  warehouse_code: string
  physical_quantity: string
  available_quantity: string
  reserved_quantity: string
  blocked_quantity: string
  inspection_quantity: string
  in_transit_quantity: string
  /** Despachado desde el depósito y aún no entregado ni devuelto (no suma a la física). */
  outbound_in_transit_quantity: string
}

/** Filtros de `GET /inventory/summary`. */
export interface SummaryListParams extends PageParams {
  customer_id?: string
  warehouse_id?: string
  product_id?: string
  q?: string
}

export const MOVEMENT_TYPES = [
  "RECEIPT",
  "ISSUE",
  "ADJUSTMENT",
  "RELOCATION",
  "STATUS_CHANGE",
  "TRANSFER_OUT",
  "TRANSFER_IN",
  "REVERSAL",
] as const
export type MovementType = (typeof MOVEMENT_TYPES)[number]

/** Movimiento de inventario (inmutable). */
export interface InventoryMovement {
  id: string
  number: string
  movement_type: MovementType
  customer_id: string
  customer_name: string
  product_id: string
  product_sku: string
  product_name: string
  lot_id: string | null
  lot_code: string | null
  serial_id: string | null
  serial_number: string | null
  quantity: string
  from_location_id: string | null
  from_location_code: string | null
  from_status: StockStatus | null
  to_location_id: string | null
  to_location_code: string | null
  to_status: StockStatus | null
  reason: string | null
  reference_type: string | null
  reference_id: string | null
  reference_number: string | null
  reverses_movement_id: string | null
  reversed_by_movement_id: string | null
  created_at: string
  created_by: UserRef | null
}

/** Filtros de `GET /inventory/movements` (más nuevos primero). */
export interface MovementListParams extends PageParams {
  customer_id?: string
  warehouse_id?: string
  location_id?: string
  product_id?: string
  lot_id?: string
  serial_id?: string
  movement_type?: MovementType
  reference_type?: string
  reference_id?: string
  date_from?: string
  date_to?: string
}

/** Clave de saldo común a las operaciones. `customer_id` solo para internos. */
export interface BalanceKey {
  customer_id?: string
  product_id: string
  lot_id?: string | null
  serial_id?: string | null
  location_id: string
}

/** `POST /inventory/relocations`. */
export interface RelocationCreate extends BalanceKey {
  to_location_id: string
  quantity: string
  stock_status?: StockStatus
  reason?: string | null
}

/** `POST /inventory/status-changes`. */
export interface StatusChangeCreate extends BalanceKey {
  quantity: string
  from_status: StockStatus
  to_status: StockStatus
  reason: string
}

/** `POST /inventory/issues`. */
export interface IssueCreate extends BalanceKey {
  quantity: string
  stock_status?: StockStatus
  reason: string
}

/** `POST /inventory/adjustments`. */
export interface AdjustmentCreate extends BalanceKey {
  stock_status?: AdjustableStatus
  /** Con signo, distinto de 0. */
  quantity_delta: string
  /** 5 a 500 caracteres. */
  reason: string
}

/** `POST /inventory/movements/{id}/reverse`. */
export interface MovementReverse {
  reason: string
}
