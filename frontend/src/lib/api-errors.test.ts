import { describe, expect, it } from "vitest"

import { describeApiError, knownApiErrorMessage } from "@/lib/api-errors"
import { describeMutationError } from "@/lib/form-errors"
import { ApiError } from "@/services/api-client"

const error = (status: number, code: string, details: Record<string, unknown> = {}) =>
  new ApiError(status, code, `texto del backend (${code})`, details)

describe("mensajes de códigos de negocio", () => {
  it.each([
    ["location_inbound_blocked", 409, /bloqueada para entrada: no admite ingresos/],
    ["location_outbound_blocked", 409, /bloqueada para salida: su existencia no se puede reservar/],
    ["lot_not_active", 409, /El lote no está activo/],
    ["serial_not_active", 409, /El número de serie no está activo/],
    ["internal_user_required", 403, /solo la pueden realizar usuarios internos/],
    ["idempotency_key_conflict", 409, /ya se había registrado con otros datos/],
    ["idempotency_key_required", 428, /identificar el envío para evitar duplicados/],
    ["invalid_idempotency_key", 422, /identificar el envío para evitar duplicados/],
  ])("%s tiene un mensaje propio", (code, status, expected) => {
    expect(describeMutationError(error(status, code))).toMatch(expected)
    expect(describeApiError(error(status, code))).toMatch(expected)
  })

  it("internal_user_required no se confunde con la falta de permisos genérica", () => {
    expect(describeMutationError(error(403, "internal_user_required"))).not.toMatch(
      /No tenés permisos/
    )
    expect(describeMutationError(error(403, "forbidden"))).toBe(
      "No tenés permisos para realizar esta acción."
    )
  })

  it("stock_held_by_discrepancy muestra lo retenido y lo operable", () => {
    expect(
      knownApiErrorMessage(
        error(409, "stock_held_by_discrepancy", {
          held: "2.000",
          operable: "3.000",
          requested: "5",
        })
      )
    ).toBe(
      "La cantidad está retenida por una discrepancia abierta: solo se libera o egresa resolviendo la discrepancia. Retenido: 2 · Operable: 3."
    )
  })

  it("insufficient_stock indica la parte en ubicaciones bloqueadas para salida", () => {
    expect(
      knownApiErrorMessage(
        error(409, "insufficient_stock", {
          available: "4.000",
          requested: "10.000",
          outbound_blocked: "6.000",
        })
      )
    ).toBe(
      "No hay existencia disponible suficiente. Disponible: 4 · Solicitado: 10. 6 están en ubicaciones bloqueadas para salida y no se pueden usar."
    )
    expect(knownApiErrorMessage(error(409, "insufficient_stock", { outbound_blocked: true }))).toBe(
      "No hay existencia disponible suficiente. Parte de la existencia está en ubicaciones bloqueadas para salida y no se puede usar."
    )
    expect(
      knownApiErrorMessage(
        error(409, "insufficient_stock", { available: "1", requested: "2", outbound_blocked: "0" })
      )
    ).toBe("No hay existencia disponible suficiente. Disponible: 1 · Solicitado: 2.")
  })

  it("los códigos sin mensaje propio conservan el texto del backend", () => {
    expect(knownApiErrorMessage(error(409, "serial_in_stock"))).toBeNull()
    expect(describeApiError(error(409, "serial_in_stock"))).toBe(
      "texto del backend (serial_in_stock) (código: serial_in_stock)"
    )
  })
})
