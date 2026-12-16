import type { FieldValues, Path, UseFormSetError } from "react-hook-form"

import { describeApiError } from "@/lib/api-errors"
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

/** Mensaje legible para mostrar como error general de un formulario. */
export function describeMutationError(error: unknown): string {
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

interface ApplyOptions<T extends FieldValues> {
  /** Campos del formulario a los que se pueden asignar errores del backend. */
  fields: readonly Path<T>[]
  /** Códigos de error de negocio (409/422) que corresponden a un campo puntual. */
  codeFields?: Partial<Record<string, Path<T>>>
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
  const known = new Set<string>(fields)
  let assigned = 0
  let focused = false
  const leftovers: string[] = []

  const assign = (field: Path<T>, message: string) => {
    setError(field, { type: "server", message }, { shouldFocus: !focused })
    focused = true
    assigned += 1
  }

  const codeField = codeFields[error.code]
  if (codeField && known.has(codeField)) assign(codeField, error.message)

  for (const [rawField, message] of Object.entries(apiFieldErrors(error))) {
    const field = (fieldAliases[rawField] ?? rawField) as Path<T>
    if (known.has(field)) {
      if (field !== codeField) assign(field, message)
    } else {
      leftovers.push(message)
    }
  }

  if (assigned === 0) return describeMutationError(error)
  return leftovers.length > 0 ? leftovers.join(" ") : null
}
