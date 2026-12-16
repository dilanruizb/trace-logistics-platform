import type { BarcodeFormat } from "@/types/identifiers"

/** Longitud de los formatos GS1 numéricos con dígito verificador. */
export const GS1_LENGTHS: Partial<Record<BarcodeFormat, number>> = {
  EAN_13: 13,
  EAN_8: 8,
  UPC_A: 12,
  GTIN_14: 14,
}

/** Verifica el dígito verificador GS1 (módulo 10, pesos 3-1 desde la derecha). */
export function hasValidGs1CheckDigit(code: string): boolean {
  if (!/^\d{2,}$/.test(code)) return false
  const digits = code.split("").map(Number)
  const check = digits.pop() as number
  let sum = 0
  digits.reverse().forEach((digit, index) => {
    sum += digit * (index % 2 === 0 ? 3 : 1)
  })
  return (10 - (sum % 10)) % 10 === check
}

/**
 * Valida un código de barras comercial según su formato. Devuelve el mensaje de error o `null`.
 * TRACE no genera estos códigos: solo verifica los existentes (el backend vuelve a validar).
 */
export function barcodeError(format: BarcodeFormat, value: string): string | null {
  const length = GS1_LENGTHS[format]
  if (length === undefined) return null
  if (!/^\d+$/.test(value) || value.length !== length) {
    return `Un código ${format.replace("_", "-")} tiene ${length} dígitos.`
  }
  if (!hasValidGs1CheckDigit(value)) return "El dígito verificador no es válido."
  return null
}
