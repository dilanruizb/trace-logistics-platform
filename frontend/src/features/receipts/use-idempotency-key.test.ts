import { describe, expect, it } from "vitest"

import {
  createIdempotencyKeyTracker,
  IDEMPOTENCY_KEY_PATTERN,
  newIdempotencyKey,
} from "@/features/receipts/use-idempotency-key"
import { ApiError } from "@/services/api-client"

function sequence() {
  let next = 0
  return () => `clave-${String((next += 1)).padStart(4, "0")}`
}

describe("clave de idempotencia de la recepción", () => {
  it("genera claves con el formato que acepta el backend", () => {
    const key = newIdempotencyKey()
    expect(key).toMatch(IDEMPOTENCY_KEY_PATTERN)
    expect(newIdempotencyKey()).not.toBe(key)
  })

  it("reutiliza la clave en reintentos tras errores de red o del servidor, aunque cambien los datos", () => {
    const tracker = createIdempotencyKeyTracker(sequence())
    const first = tracker.keyFor({ quantity: "5" })
    tracker.failed(new ApiError(0, "network_error", "sin conexión"))
    expect(tracker.keyFor({ quantity: "5" })).toBe(first)
    tracker.failed(new ApiError(503, "http_error", "no disponible"))
    // El envío anterior pudo haberse procesado: no se arriesga un duplicado.
    expect(tracker.keyFor({ quantity: "6" })).toBe(first)
  })

  it("tras un rechazo 4xx conserva la clave si no hay cambios y la rota si los hay", () => {
    const tracker = createIdempotencyKeyTracker(sequence())
    const first = tracker.keyFor({ quantity: "5" })
    tracker.failed(new ApiError(422, "validation_error", "inválido"))
    expect(tracker.keyFor({ quantity: "5" })).toBe(first)
    const second = tracker.keyFor({ quantity: "4" })
    expect(second).not.toBe(first)
    // La clave nueva se conserva mientras no haya otro rechazo.
    expect(tracker.keyFor({ quantity: "3" })).toBe(second)
  })

  it("descarta la clave si el backend la considera inválida o ausente", () => {
    const tracker = createIdempotencyKeyTracker(sequence())
    const first = tracker.keyFor({ quantity: "5" })
    tracker.failed(new ApiError(422, "invalid_idempotency_key", "mal formada"))
    expect(tracker.keyFor({ quantity: "5" })).not.toBe(first)
  })

  it("no rota por 429 (reintentable)", () => {
    const tracker = createIdempotencyKeyTracker(sequence())
    const first = tracker.keyFor({ quantity: "5" })
    tracker.failed(new ApiError(429, "rate_limited", "esperá"))
    expect(tracker.keyFor({ quantity: "6" })).toBe(first)
  })
})
