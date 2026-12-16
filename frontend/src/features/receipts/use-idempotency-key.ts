import { useState } from "react"

import { isApiError } from "@/services/api-client"

/** Formato aceptado por el backend para `Idempotency-Key`. */
export const IDEMPOTENCY_KEY_PATTERN = /^[A-Za-z0-9_-]{8,64}$/

/**
 * Clave nueva (UUID v4, 36 caracteres). `crypto.randomUUID()` solo existe en contextos seguros:
 * si no está disponible se arma el UUID con `crypto.getRandomValues()`.
 */
export function newIdempotencyKey(): string {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID()
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  bytes[6] = (bytes[6] & 0x0f) | 0x40
  bytes[8] = (bytes[8] & 0x3f) | 0x80
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("")
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`
}

/** Códigos que indican que la clave misma no sirve: se descarta y se genera otra. */
const INVALID_KEY_CODES = new Set(["idempotency_key_required", "invalid_idempotency_key"])

/** Estados 4xx que no son un rechazo definitivo del envío (se puede reintentar igual). */
const RETRYABLE_STATUSES = new Set([408, 429])

interface KeyState {
  key: string | null
  /** Cuerpo serializado del último envío con `key`. */
  lastBody: string | null
  /** El backend rechazó el envío (4xx): si cambian los datos corresponde una clave nueva. */
  rotateOnChange: boolean
}

export interface IdempotencyKeyTracker {
  /** Clave para enviar `body`: la misma en los reintentos; nueva si cambió tras un rechazo. */
  keyFor: (body: unknown) => string
  /** Registra el resultado fallido del envío para decidir si la próxima vez se rota la clave. */
  failed: (error: unknown) => void
}

/**
 * Clave de idempotencia por intento de formulario. Los reintentos del mismo envío (error de red,
 * error del servidor, doble clic) reutilizan la clave, de modo que el backend nunca registre dos
 * veces lo mismo. Si el backend rechazó el envío con un 4xx (validación o regla de negocio) y el
 * usuario cambia los datos, se genera una clave nueva.
 */
export function createIdempotencyKeyTracker(
  generate: () => string = newIdempotencyKey
): IdempotencyKeyTracker {
  const state: KeyState = { key: null, lastBody: null, rotateOnChange: false }
  return {
    keyFor(body) {
      const serialized = JSON.stringify(body)
      if (state.key === null || (state.rotateOnChange && serialized !== state.lastBody)) {
        state.key = generate()
        state.rotateOnChange = false
      }
      state.lastBody = serialized
      return state.key
    },
    failed(error) {
      if (!isApiError(error)) return
      if (INVALID_KEY_CODES.has(error.code)) {
        state.key = null
        state.rotateOnChange = false
        return
      }
      // Sin respuesta (red), 5xx, 408 o 429: el envío pudo haberse procesado; se conserva la clave.
      if (error.status >= 400 && error.status < 500 && !RETRYABLE_STATUSES.has(error.status)) {
        state.rotateOnChange = true
      }
    },
  }
}

/** `createIdempotencyKeyTracker` estable durante la vida del componente (un formulario). */
export function useIdempotencyKey(): IdempotencyKeyTracker {
  const [tracker] = useState(() => createIdempotencyKeyTracker())
  return tracker
}
