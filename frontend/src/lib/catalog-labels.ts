import type { BarcodeFormat, IdentifierType, ScanMatchType } from "@/types/identifiers"
import type { LotStatus } from "@/types/lots"
import type { TrackingType, UnitOfMeasure } from "@/types/products"
import type { SerialStatus } from "@/types/serials"

export const UNIT_LABELS: Record<UnitOfMeasure, string> = {
  UNIT: "Unidad",
  BOX: "Caja",
  PACK: "Paquete",
  PALLET: "Pallet",
  KG: "Kilogramo",
  G: "Gramo",
  L: "Litro",
  ML: "Mililitro",
  M: "Metro",
  M2: "Metro cuadrado",
  M3: "Metro cúbico",
}

export const TRACKING_LABELS: Record<TrackingType, string> = {
  NONE: "Sin seguimiento",
  LOT: "Por lote",
  SERIAL: "Por número de serie",
}

export const IDENTIFIER_TYPE_LABELS: Record<IdentifierType, string> = {
  BARCODE: "Código de barras",
  INTERNAL: "Código interno",
  QR: "Código QR",
}

export const BARCODE_FORMAT_LABELS: Record<BarcodeFormat, string> = {
  EAN_13: "EAN-13",
  EAN_8: "EAN-8",
  UPC_A: "UPC-A",
  GTIN_14: "GTIN-14",
  CODE_128: "Code 128",
  CODE_39: "Code 39",
  OTHER: "Otro",
}

export const LOT_STATUS_LABELS: Record<LotStatus, string> = {
  ACTIVE: "Activo",
  QUARANTINE: "En cuarentena",
  BLOCKED: "Bloqueado",
  INACTIVE: "Inactivo",
}

export const SERIAL_STATUS_LABELS: Record<SerialStatus, string> = {
  ACTIVE: "Activo",
  BLOCKED: "Bloqueado",
  INACTIVE: "Inactivo",
}

export const MATCH_TYPE_LABELS: Record<ScanMatchType, string> = {
  identifier: "Identificador",
  sku: "SKU",
  internal_code: "Código interno",
  lot: "Lote",
  serial: "Número de serie",
}

/** Opciones `{value, label}` a partir de un diccionario de etiquetas. */
export function optionsFrom<K extends string>(
  labels: Record<K, string>,
  order: readonly K[]
): { value: K; label: string }[] {
  return order.map((value) => ({ value, label: labels[value] }))
}

/** Número decimal en string ("1.250") con formato local, o "—". */
export function formatDecimal(value: string | null | undefined, unit?: string): string {
  if (value === null || value === undefined || value === "") return "—"
  const number = Number(value)
  if (!Number.isFinite(number)) return value
  const text = number.toLocaleString("es-AR", { maximumFractionDigits: 6 })
  return unit ? `${text} ${unit}` : text
}

/** Fecha `YYYY-MM-DD` (sin zona horaria) como "16/12/2026". */
export function formatPlainDate(value: string | null | undefined): string {
  if (!value) return "—"
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(value)
  return match ? `${match[3]}/${match[2]}/${match[1]}` : value
}
