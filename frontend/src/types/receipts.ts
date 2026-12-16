import type { PageParams } from "@/types/api"
import type { AuditFields, UserRef } from "@/types/common"
import type { Discrepancy } from "@/types/discrepancies"
import type { TrackingType } from "@/types/products"

export const RECEIPT_ORDER_STATUSES = [
  "OPEN",
  "PARTIALLY_RECEIVED",
  "RECEIVED",
  "CLOSED",
  "CANCELLED",
] as const
export type ReceiptOrderStatus = (typeof RECEIPT_ORDER_STATUSES)[number]

/** Línea de una orden de recepción. Cantidades como string decimal (`"12.000"`). */
export interface ReceiptOrderLine {
  id: string
  product_id: string
  product_sku: string
  product_name: string
  tracking_type: TrackingType
  expected_quantity: string
  /** Buena + dañada + sobrante. */
  received_quantity: string
  /** Lo que pasó a disponible. */
  accepted_quantity: string
  damaged_quantity: string
  overage_quantity: string
  /** max(esperada − aceptada − dañada, 0). */
  pending_quantity: string
  notes: string | null
}

/** `GET /receipt-orders` (elementos) y `GET /receipt-orders/{id}`. */
export interface ReceiptOrder extends AuditFields {
  id: string
  number: string
  customer_id: string
  customer_name: string
  warehouse_id: string
  warehouse_code: string
  supplier_name: string
  supplier_reference: string | null
  expected_date: string | null
  status: ReceiptOrderStatus
  notes: string | null
  lines: ReceiptOrderLine[]
  receipts_count: number
  open_discrepancies_count: number
}

/** Filtros de `GET /receipt-orders`. */
export interface ReceiptOrderListParams extends PageParams {
  q?: string
  customer_id?: string
  warehouse_id?: string
  status?: ReceiptOrderStatus
}

export interface ReceiptOrderLineCreate {
  product_id: string
  expected_quantity: string
  notes?: string | null
}

/** Cuerpo de `POST /receipt-orders`. */
export interface ReceiptOrderCreate {
  /** Obligatorio para internos; los externos quedan forzados a su cliente. */
  customer_id?: string
  warehouse_id: string
  supplier_name: string
  supplier_reference?: string | null
  expected_date?: string | null
  notes?: string | null
  lines: ReceiptOrderLineCreate[]
}

/** Cuerpo de `PATCH /receipt-orders/{id}` (solo `OPEN` sin recepciones: datos de cabecera). */
export interface ReceiptOrderUpdate {
  supplier_name?: string
  supplier_reference?: string | null
  expected_date?: string | null
  notes?: string | null
}

/** Cuerpo de `POST /receipt-orders/{id}/close`. */
export interface ReceiptOrderClose {
  reason: string
}

/** Línea de una recepción registrada. */
export interface ReceiptLine {
  id: string
  order_line_id: string | null
  product_id: string
  product_sku: string
  product_name: string
  lot_id: string | null
  lot_code: string | null
  serial_ids: string[]
  serial_numbers: string[]
  /** Cantidad buena. */
  quantity: string
  damaged_quantity: string
  accepted_quantity: string
  overage_quantity: string
  location_id: string
  notes: string | null
}

/** Evidencia adjunta a una recepción. */
export interface Evidence {
  id: string
  receipt_id: string
  file_name: string
  content_type: string
  size_bytes: number
  sha256: string
  description: string | null
  uploaded_at: string
  uploaded_by: UserRef | null
}

/** `GET /receipts` (elementos) y `GET /receipts/{id}`. */
export interface Receipt extends AuditFields {
  id: string
  number: string
  receipt_order_id: string
  receipt_order_number: string
  customer_id: string
  customer_name: string
  warehouse_id: string
  location_id: string
  location_code: string
  received_at: string
  received_by: UserRef | null
  notes: string | null
  lines: ReceiptLine[]
  evidences: Evidence[]
  discrepancies: Discrepancy[]
}

/** Filtros de `GET /receipts`. */
export interface ReceiptListParams extends PageParams {
  q?: string
  customer_id?: string
  warehouse_id?: string
  receipt_order_id?: string
}

/** Línea de `POST /receipt-orders/{id}/receipts`: `order_line_id` o (no esperado) `product_id`. */
export interface ReceiptLineCreate {
  order_line_id?: string
  product_id?: string
  quantity: string
  damaged_quantity?: string
  lot_code?: string
  manufactured_on?: string | null
  expires_on?: string | null
  serial_numbers?: string[]
  location_id?: string
  notes?: string | null
}

/** Cuerpo de `POST /receipt-orders/{id}/receipts`. */
export interface ReceiptCreate {
  location_id: string
  received_at?: string
  notes?: string | null
  lines: ReceiptLineCreate[]
}
