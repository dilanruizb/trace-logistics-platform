import type { PageParams } from "@/types/api"
import type { AuditFields } from "@/types/common"

export const UNITS_OF_MEASURE = [
  "UNIT",
  "BOX",
  "PACK",
  "PALLET",
  "KG",
  "G",
  "L",
  "ML",
  "M",
  "M2",
  "M3",
] as const
export type UnitOfMeasure = (typeof UNITS_OF_MEASURE)[number]

export const TRACKING_TYPES = ["NONE", "LOT", "SERIAL"] as const
export type TrackingType = (typeof TRACKING_TYPES)[number]

/**
 * `GET /products` (elementos) y `GET /products/{id}`. Los numéricos viajan como string decimal
 * (`"1.250"`) para no perder precisión.
 */
export interface Product extends AuditFields {
  id: string
  customer_id: string
  customer_name: string
  sku: string
  name: string
  description: string | null
  brand: string | null
  model: string | null
  category_id: string | null
  category_name: string | null
  category_path: string | null
  internal_code: string | null
  unit_of_measure: UnitOfMeasure
  weight_kg: string | null
  length_cm: string | null
  width_cm: string | null
  height_cm: string | null
  volume_m3: string | null
  tracking_type: TrackingType
  requires_expiration: boolean
  is_active: boolean
  identifiers_count: number
  lots_count: number
  serials_count: number
}

/** Filtros de `GET /products`. `q` busca en SKU, nombre, marca, modelo y código interno. */
export interface ProductListParams extends PageParams {
  q?: string
  customer_id?: string
  category_id?: string
  include_subcategories?: boolean
  tracking_type?: TrackingType
  is_active?: boolean
}

/** Cuerpo de `POST /products`. */
export interface ProductCreate {
  customer_id?: string
  sku: string
  name: string
  description?: string | null
  brand?: string | null
  model?: string | null
  category_id?: string | null
  internal_code?: string | null
  unit_of_measure: UnitOfMeasure
  weight_kg?: string | null
  length_cm?: string | null
  width_cm?: string | null
  height_cm?: string | null
  volume_m3?: string | null
  tracking_type?: TrackingType
  requires_expiration?: boolean
}

/** Cuerpo de `PATCH /products/{id}` (todo menos `customer_id` y `sku`). */
export type ProductUpdate = Partial<Omit<ProductCreate, "customer_id" | "sku">>

/** Cuerpo de `POST /products/{id}/transfer-owner`. */
export interface ProductTransferOwner {
  target_customer_id: string
  /** 10 a 500 caracteres. */
  reason: string
  category_id?: string | null
}
