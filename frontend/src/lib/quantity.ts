import type { TrackingType, UnitOfMeasure } from "@/types/products"

/** Unidades discretas: sus cantidades deben ser enteras. */
export const DISCRETE_UNITS: ReadonlySet<UnitOfMeasure> = new Set(["UNIT", "BOX", "PACK", "PALLET"])

/** Máximo de decimales de una cantidad (numeric(…,3) en PostgreSQL). */
export const QUANTITY_PLACES = 3

const DECIMAL_PATTERN = /^\d{1,12}(\.\d{1,3})?$/
const SIGNED_PATTERN = /^[+-]?\d{1,12}(\.\d{1,3})?$/

/**
 * La cantidad debe ser entera: unidades discretas (`UNIT, BOX, PACK, PALLET`) o productos con
 * número de serie. El backend vuelve a validarlo (422).
 */
export function requiresIntegerQuantity(
  unit: UnitOfMeasure | null | undefined,
  tracking?: TrackingType | null
): boolean {
  return tracking === "SERIAL" || (unit !== null && unit !== undefined && DISCRETE_UNITS.has(unit))
}

/** Normaliza lo tipeado: recorta y acepta coma decimal (`"1,5"` ⇒ `"1.5"`). */
export function normalizeQuantity(value: string): string {
  return value.trim().replace(",", ".")
}

export interface QuantityRules {
  /** Debe ser entera. */
  integer?: boolean
  /** Admite 0 (p. ej. la cantidad buena de una línea de recepción). */
  allowZero?: boolean
  /** Admite signo (ajustes); en ese caso 0 nunca es válido. */
  signed?: boolean
  /** Máximo admitido (valor absoluto), como string decimal. */
  max?: string | null
}

/**
 * Valida una cantidad ya normalizada. Devuelve el mensaje de error o `null` si es válida.
 * Es una ayuda para el usuario: la validación definitiva la hace el backend.
 */
export function quantityError(value: string, rules: QuantityRules = {}): string | null {
  const { integer = false, allowZero = false, signed = false, max } = rules
  if (value === "") return "Ingresá la cantidad."
  if (!(signed ? SIGNED_PATTERN : DECIMAL_PATTERN).test(value)) {
    return signed
      ? `Ingresá un número con signo (hasta ${QUANTITY_PLACES} decimales).`
      : `Ingresá un número (hasta ${QUANTITY_PLACES} decimales).`
  }
  const number = Number(value)
  if (number === 0 && (signed || !allowZero)) {
    return signed ? "La cantidad no puede ser 0." : "La cantidad debe ser mayor que 0."
  }
  if (integer && !Number.isInteger(number)) return "La cantidad debe ser un número entero."
  if (max !== null && max !== undefined && Math.abs(number) > Number(max)) {
    return `La cantidad no puede superar ${formatQuantity(max)}.`
  }
  return null
}

/** `"12.000"` ⇒ `"12"`; `"1.250"` ⇒ `"1,25"`. Para mostrar cantidades. */
export function formatQuantity(value: string | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—"
  const number = Number(value)
  if (!Number.isFinite(number)) return value
  return number.toLocaleString("es-AR", { maximumFractionDigits: QUANTITY_PLACES })
}

/** `true` si la cantidad (string decimal) es mayor que 0. */
export function isPositive(value: string | null | undefined): boolean {
  return Number(value ?? 0) > 0
}
