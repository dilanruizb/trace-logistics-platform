import type { PageParams } from "@/types/api"
import type { AuditFields } from "@/types/common"

export const LOT_STATUSES = ["ACTIVE", "QUARANTINE", "BLOCKED", "INACTIVE"] as const
export type LotStatus = (typeof LOT_STATUSES)[number]

/** `GET /lots` (elementos) y `GET /lots/{id}`. Fechas `YYYY-MM-DD`. */
export interface Lot extends AuditFields {
  id: string
  product_id: string
  product_sku: string
  product_name: string
  customer_id: string
  customer_name: string
  lot_code: string
  manufactured_on: string | null
  expires_on: string | null
  is_expired: boolean
  status: LotStatus
  notes: string | null
}

/** Filtros de `GET /lots`. */
export interface LotListParams extends PageParams {
  q?: string
  customer_id?: string
  product_id?: string
  status?: LotStatus
  expired?: boolean
  expires_before?: string
}

/** Cuerpo de `POST /lots`. */
export interface LotCreate {
  product_id: string
  lot_code: string
  manufactured_on?: string | null
  expires_on?: string | null
  status?: LotStatus
  notes?: string | null
}

/**
 * Cuerpo de `PATCH /lots/{id}` (no el código). Pasar de `BLOCKED`/`QUARANTINE` a `ACTIVE` es una
 * reactivación: exige el permiso `lots.release` y `status_reason` (5..500).
 */
export interface LotUpdate {
  manufactured_on?: string | null
  expires_on?: string | null
  status?: LotStatus
  status_reason?: string
  notes?: string | null
}
