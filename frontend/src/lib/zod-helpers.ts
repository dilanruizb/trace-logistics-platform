import { z } from "zod"

/** Texto obligatorio recortado. */
export function requiredText(max: number, requiredMessage: string) {
  return z.string().trim().min(1, requiredMessage).max(max, `Máximo ${max} caracteres.`)
}

/** Texto opcional recortado: vacío ⇒ `null`. */
export function optionalText(max: number) {
  return z
    .string()
    .trim()
    .max(max, `Máximo ${max} caracteres.`)
    .transform((value) => (value === "" ? null : value))
}

/** Email opcional: vacío ⇒ `null`. */
export function optionalEmail() {
  return z
    .string()
    .trim()
    .max(254, "Máximo 254 caracteres.")
    .refine((value) => value === "" || z.email().safeParse(value).success, "Email inválido.")
    .transform((value) => (value === "" ? null : value))
}

/**
 * Número decimal positivo opcional, enviado como string (acepta coma decimal): vacío ⇒ `null`.
 * Los numéricos viajan como string para no perder precisión. `places` y `integerDigits` siguen
 * la precisión de la columna en PostgreSQL (p. ej. peso numeric(12,3) ⇒ 3 decimales, 9 enteros).
 */
export function optionalPositiveDecimal(places = 6, integerDigits = 8) {
  const pattern = new RegExp(`^\\d{1,${integerDigits}}(\\.\\d{1,${places}})?$`)
  return z
    .string()
    .trim()
    .transform((value) => value.replace(",", "."))
    .refine(
      (value) => value === "" || (pattern.test(value) && Number(value) > 0),
      `Ingresá un número mayor que 0 (hasta ${places} decimales).`
    )
    .transform((value) => (value === "" ? null : value))
}

/** Fecha opcional `YYYY-MM-DD` (input type="date"): vacío ⇒ `null`. */
export function optionalDate() {
  return z
    .string()
    .trim()
    .refine((value) => value === "" || /^\d{4}-\d{2}-\d{2}$/.test(value), "Fecha inválida.")
    .transform((value) => (value === "" ? null : value))
}

/**
 * Solo los campos que cambiaron respecto del registro original (para `PATCH`): no se reenvían
 * valores sin cambios ni campos que el backend no permite editar.
 */
export function changedFields<T extends object>(
  original: Partial<Record<keyof T, unknown>>,
  next: T
): Partial<T> {
  const result: Partial<T> = {}
  for (const key of Object.keys(next) as (keyof T)[]) {
    const before = original[key] ?? null
    const after = next[key] ?? null
    if (before !== after) result[key] = next[key]
  }
  return result
}
