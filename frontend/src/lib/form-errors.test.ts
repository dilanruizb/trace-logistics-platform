import { describe, expect, it, vi } from "vitest"

import { applyApiErrors } from "@/lib/form-errors"
import { ApiError } from "@/services/api-client"

/** `details` como los arma `field_error` del backend (rutas con punto anidadas). */
function fieldError(path: string, message: string) {
  let node: unknown = [message]
  for (const part of path.split(".").reverse()) node = { [part]: node }
  return { errors: { json: node } }
}

describe("applyApiErrors con códigos de negocio por campo", () => {
  it("asigna invalid_staging_location al campo con el mensaje propio", () => {
    const setError = vi.fn()
    const error = new ApiError(
      422,
      "invalid_staging_location",
      "La ubicación de despacho no pertenece al depósito del pedido.",
      fieldError("staging_location_id", "La ubicación de despacho no pertenece al depósito.")
    )
    const general = applyApiErrors(error, setError, {
      fields: ["staging_location_id"],
      codeFields: { invalid_staging_location: "staging_location_id" },
    })
    expect(general).toBeNull()
    expect(setError).toHaveBeenCalledTimes(1)
    expect(setError).toHaveBeenCalledWith(
      "staging_location_id",
      { type: "server", message: expect.stringMatching(/ubicación de despacho no es válida/) },
      { shouldFocus: true }
    )
  })

  it("con un comodín asigna el mensaje propio a la línea que indica el backend", () => {
    const setError = vi.fn()
    const error = new ApiError(
      422,
      "approved_exceeds_requested",
      "texto del backend",
      fieldError("lines.1.approved_quantity", "texto del backend")
    )
    const general = applyApiErrors(error, setError, {
      fields: ["notes", "lines", "lines.*.approved_quantity"],
      codeFields: { approved_exceeds_requested: "lines.*.approved_quantity" },
    })
    expect(general).toBeNull()
    expect(setError).toHaveBeenCalledTimes(1)
    expect(setError).toHaveBeenCalledWith(
      "lines.1.approved_quantity",
      {
        type: "server",
        message: "La cantidad aprobada no puede superar la cantidad pedida.",
      },
      { shouldFocus: true }
    )
  })

  it("el comodín de un código no cambia los mensajes de otros códigos", () => {
    const setError = vi.fn()
    const error = new ApiError(
      422,
      "validation_error",
      "Datos inválidos",
      fieldError("lines.0.approved_quantity", "Debe ser un número.")
    )
    applyApiErrors(error, setError, {
      fields: ["lines.*.approved_quantity"],
      codeFields: { approved_exceeds_requested: "lines.*.approved_quantity" },
    })
    expect(setError).toHaveBeenCalledWith(
      "lines.0.approved_quantity",
      { type: "server", message: "Debe ser un número." },
      { shouldFocus: true }
    )
  })

  it("nothing_approved queda en el campo lines con el mensaje propio", () => {
    const setError = vi.fn()
    const error = new ApiError(
      422,
      "nothing_approved",
      "texto del backend",
      fieldError("lines", "texto del backend")
    )
    const general = applyApiErrors(error, setError, {
      fields: ["notes", "lines", "lines.*.approved_quantity"],
      codeFields: { nothing_approved: "lines" },
    })
    expect(general).toBeNull()
    expect(setError).toHaveBeenCalledTimes(1)
    expect(setError).toHaveBeenCalledWith(
      "lines",
      { type: "server", message: expect.stringMatching(/Todas las cantidades aprobadas son cero/) },
      { shouldFocus: true }
    )
  })
})
