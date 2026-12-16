import type { FieldValues, Path, UseFormSetError } from "react-hook-form"

import { describeApiError, knownApiErrorMessage } from "@/lib/api-errors"
import { isApiError } from "@/services/api-client"

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value)
}

function firstMessage(value: unknown): string | null {
  if (typeof value === "string") return value
  if (Array.isArray(value)) {
    for (const item of value) {
      const message = firstMessage(item)
      if (message) return message
    }
    return null
  }
  if (isRecord(value)) {
    for (const item of Object.values(value)) {
      const message = firstMessage(item)
      if (message) return message
    }
  }
  return null
}

/**
 * Errores por campo enviados por el backend en `details.errors.json` (formato de webargs /
 * Marshmallow: `{"campo": ["mensaje", ...]}`).
 */
export function apiFieldErrors(error: unknown): Record<string, string> {
  if (!isApiError(error)) return {}
  const errors = error.details.errors
  if (!isRecord(errors)) return {}
  const json = isRecord(errors.json) ? errors.json : errors
  const result: Record<string, string> = {}
  for (const [field, value] of Object.entries(json)) {
    const message = firstMessage(value)
    if (message) result[field] = message
  }
  return result
}

/**
 * Errores anidados del backend aplanados con rutas de punto (`{"lines": {"0": {"quantity":
 * [...]}}}` ⇒ `"lines.0.quantity"`), como los nombres de campo de React Hook Form.
 */
export function flattenFieldErrors(value: unknown, prefix: string): Record<string, string> {
  const result: Record<string, string> = {}
  if (typeof value === "string") {
    result[prefix] = value
    return result
  }
  if (Array.isArray(value)) {
    const message = firstMessage(value)
    if (message) result[prefix] = message
    return result
  }
  if (isRecord(value)) {
    for (const [key, nested] of Object.entries(value)) {
      Object.assign(result, flattenFieldErrors(nested, prefix ? `${prefix}.${key}` : key))
    }
  }
  return result
}

/** Mensaje legible para mostrar como error general de un formulario. */
export function describeMutationError(error: unknown): string {
  const known = knownApiErrorMessage(error)
  if (known) return known
  if (isApiError(error) && error.status === 403) {
    return error.code === "customer_scope_violation"
      ? "No tenés acceso a ese cliente."
      : "No tenés permisos para realizar esta acción."
  }
  if (isApiError(error) && error.status === 404) {
    return "El registro ya no existe o no tenés acceso a él."
  }
  return describeApiError(error)
}

function rawErrors(error: { details: Record<string, unknown> }): Record<string, unknown> {
  const errors = error.details.errors
  if (!isRecord(errors)) return {}
  return isRecord(errors.json) ? errors.json : errors
}

/** `lines.0.quantity` es conocido si se declaró `lines.*.quantity` (comodín de índice). */
function isKnownPath(path: string, known: ReadonlySet<string>): boolean {
  if (known.has(path)) return true
  return known.has(path.replace(/\.\d+(?=\.|$)/g, ".*"))
}

interface ApplyOptions<T extends FieldValues> {
  /**
   * Campos del formulario a los que se pueden asignar errores del backend. Para campos de
   * listas se usa `*` como índice (`"lines.*.quantity"`).
   */
  fields: readonly (Path<T> | `${string}.*.${string}`)[]
  /**
   * Códigos de error de negocio (409/422) que corresponden a un campo puntual. Con `*` como
   * índice (`"lines.*.quantity"`) el mensaje propio del código se asigna a las líneas que el
   * backend señale en `details.errors`.
   */
  codeFields?: Partial<Record<string, Path<T> | `${string}.*.${string}`>>
  /** Traducción de nombres de campo del backend a nombres del formulario. */
  fieldAliases?: Partial<Record<string, Path<T>>>
}

/**
 * Asigna a los campos del formulario los errores que devolvió el backend (que es quien manda):
 * los de validación (`422` con `details.errors.json`) y los códigos de negocio conocidos (p. ej.
 * `409 sku_already_exists` → `sku`). Devuelve el mensaje general a mostrar, o `null` si todos
 * los errores quedaron asociados a un campo.
 */
export function applyApiErrors<T extends FieldValues>(
  error: unknown,
  setError: UseFormSetError<T>,
  { fields, codeFields = {}, fieldAliases = {} }: ApplyOptions<T>
): string | null {
  if (!isApiError(error)) return describeMutationError(error)
  const known = new Set<string>(fields as readonly string[])
  let assigned = 0
  let focused = false
  const leftovers: string[] = []

  const assign = (field: Path<T>, message: string) => {
    setError(field, { type: "server", message }, { shouldFocus: !focused })
    focused = true
    assigned += 1
  }

  const codeTarget = codeFields[error.code]
  const codePattern = codeTarget?.includes("*") ? codeTarget : undefined
  const codeField = codePattern ? undefined : (codeTarget as Path<T> | undefined)
  if (codeField && known.has(codeField)) {
    assign(codeField, knownApiErrorMessage(error) ?? error.message)
  }
  const codeMessage = knownApiErrorMessage(error)
  /** Mensaje propio del código si el campo corresponde al comodín declarado para el código. */
  const messageFor = (path: string, fallback: string) =>
    codePattern && codeMessage && isKnownPath(path, new Set([codePattern])) ? codeMessage : fallback

  const raw = rawErrors(error)
  for (const [rawField, message] of Object.entries(apiFieldErrors(error))) {
    const field = (fieldAliases[rawField] ?? rawField) as Path<T>
    // Errores anidados (p. ej. de una línea): se asignan a los campos de la línea si existen.
    let nestedAssigned = false
    if (isRecord(raw[rawField])) {
      for (const [path, nestedMessage] of Object.entries(
        flattenFieldErrors(raw[rawField], field)
      )) {
        const target = fieldAliases[path] ?? path
        if (isKnownPath(target, known)) {
          assign(target as Path<T>, messageFor(target, nestedMessage))
          nestedAssigned = true
        }
      }
    }
    if (nestedAssigned) continue
    if (known.has(field)) {
      if (field !== codeField) assign(field, message)
    } else {
      leftovers.push(message)
    }
  }

  if (assigned === 0) return describeMutationError(error)
  return leftovers.length > 0 ? leftovers.join(" ") : null
}
