import type { PageParams } from "@/types/api"
import type { AuditFields } from "@/types/common"

export const SERIAL_STATUSES = ["ACTIVE", "BLOCKED", "INACTIVE"] as const
export type SerialStatus = (typeof SERIAL_STATUSES)[number]

/** `GET /serials` (elementos) y `GET /serials/{id}`. */
export interface Serial extends AuditFields {
  id: string
  product_id: string
  product_sku: string
  product_name: string
  customer_id: string
  customer_name: string
  serial_number: string
  status: SerialStatus
  registered_at: string
  notes: string | null
}

/** Filtros de `GET /serials`. */
export interface SerialListParams extends PageParams {
  q?: string
  customer_id?: string
  product_id?: string
  status?: SerialStatus
}

/** Cuerpo de `POST /serials`. */
export interface SerialCreate {
  product_id: string
  serial_number: string
  status?: SerialStatus
  notes?: string | null
}

/**
 * Cuerpo de `PATCH /serials/{id}`. Pasar de `BLOCKED` a `ACTIVE` es una reactivación: exige el
 * permiso `lots.release` y `status_reason` (5..500).
 */
export interface SerialUpdate {
  status?: SerialStatus
  status_reason?: string
  notes?: string | null
}
