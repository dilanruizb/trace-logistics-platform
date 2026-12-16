import { describe, expect, it } from "vitest"

import { describeApiError, knownApiErrorMessage } from "@/lib/api-errors"
import { describeMutationError } from "@/lib/form-errors"
import { ApiError } from "@/services/api-client"

const error = (status: number, code: string) =>
  new ApiError(status, code, `texto del backend (${code})`, {})

describe("mensajes de códigos de negocio de pedidos y preparación", () => {
  it.each([
    ["invalid_staging_location", 422, /ubicación de despacho no es válida/],
    ["invalid_assignee", 422, /no puede preparar pedidos de este cliente/],
    ["picking_not_open", 409, /La preparación ya está cerrada/],
    ["picking_not_pending", 409, /solo se inicia una preparación pendiente/],
    ["reservation_changed", 409, /La reserva de esta línea cambió.*Recargamos la preparación/],
    ["difference_already_reviewed", 409, /ya revisó esta diferencia/],
    ["picking_line_already_open", 409, /ya está incluida en otra preparación abierta/],
    ["order_cancelled", 409, /El pedido está cancelado/],
    ["nothing_to_close", 409, /No hay cantidades pendientes sin reservar/],
    ["request_not_draft", 409, /ya no está en borrador/],
    ["request_not_cancellable", 409, /ya no se puede cancelar/],
    ["request_already_converted", 409, /ya fue convertida/],
    ["approved_exceeds_requested", 422, /no puede superar la cantidad pedida/],
    ["nothing_approved", 422, /Todas las cantidades aprobadas son cero/],
    [
      "reservation_managed_by_order",
      409,
      /La reserva pertenece a un pedido: se libera o se consume desde el pedido/,
    ],
    ["concurrency_conflict", 409, /Otra operación modificó estos datos al mismo tiempo/],
  ])("%s tiene un mensaje propio en español", (code, status, expected) => {
    expect(knownApiErrorMessage(error(status, code))).toMatch(expected)
    expect(describeMutationError(error(status, code))).toMatch(expected)
    expect(describeApiError(error(status, code))).toMatch(expected)
    expect(describeApiError(error(status, code))).not.toContain("texto del backend")
  })
})
