import type { AuditFields } from "@/types/common"
import type { Lot } from "@/types/lots"
import type { TrackingType } from "@/types/products"
import type { Serial } from "@/types/serials"

export const IDENTIFIER_TYPES = ["BARCODE", "INTERNAL", "QR"] as const
export type IdentifierType = (typeof IDENTIFIER_TYPES)[number]

export const BARCODE_FORMATS = [
  "EAN_13",
  "EAN_8",
  "UPC_A",
  "GTIN_14",
  "CODE_128",
  "CODE_39",
  "OTHER",
] as const
export type BarcodeFormat = (typeof BARCODE_FORMATS)[number]

/** `GET /products/{id}/identifiers`. */
export interface ProductIdentifier extends AuditFields {
  id: string
  product_id: string
  customer_id: string
  identifier_type: IdentifierType
  barcode_format: BarcodeFormat | null
  value: string
  is_primary: boolean
  is_active: boolean
  notes: string | null
}

/**
 * Cuerpo de `POST /products/{id}/identifiers`. `value`: obligatorio en BARCODE, opcional en
 * INTERNAL (si falta se genera) y prohibido en QR (siempre se genera).
 */
export interface IdentifierCreate {
  identifier_type: IdentifierType
  barcode_format?: BarcodeFormat
  value?: string
  is_primary?: boolean
  notes?: string | null
}

/** Cuerpo de `PATCH /identifiers/{id}` (el valor no se edita). */
export interface IdentifierUpdate {
  is_primary?: boolean
  is_active?: boolean
  notes?: string | null
}

/** Resumen de producto dentro de una coincidencia de búsqueda por código. */
export interface ProductSummary {
  id: string
  sku: string
  name: string
  customer_id: string
  customer_name: string
  is_active: boolean
  tracking_type: TrackingType
}

export type ScanMatchType = "identifier" | "sku" | "internal_code" | "lot" | "serial"

export interface ScanMatch {
  match_type: ScanMatchType
  product: ProductSummary
  identifier: ProductIdentifier | null
  lot: Lot | null
  serial: Serial | null
}

/** Respuesta de `GET /identifiers/lookup?code=`. */
export interface LookupResponse {
  code: string
  matches: ScanMatch[]
}
