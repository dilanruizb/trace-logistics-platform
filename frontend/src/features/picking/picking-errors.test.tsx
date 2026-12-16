import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { apiError, mockApi } from "@/test/fetch-mock"
import { makePickingLine, makePickingOrder } from "@/test/order-fixtures"
import { renderRoute } from "@/test/render"

describe("Preparación: errores de negocio", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("ante 409 reservation_changed al confirmar recarga la preparación y lo explica", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /picking-orders/pk-1": makePickingOrder({ lines: [makePickingLine({ id: "pl-1" })] }),
      "POST /picking-orders/pk-1/lines/pl-1/confirm": () =>
        apiError(409, "reservation_changed", "La reserva de la línea cambió"),
    })
    renderRoute("/preparacion/pk-1")
    await user.click(await screen.findByRole("button", { name: "Confirmar línea 1" }))
    const form = within(await screen.findByRole("form", { name: "Confirmar línea" }))
    expect(api.calls("GET /picking-orders/pk-1")).toHaveLength(1)

    await user.click(form.getByRole("button", { name: "Confirmar" }))
    expect(await form.findByText(/Recargamos la preparación/)).toBeInTheDocument()
    await waitFor(() => expect(api.calls("GET /picking-orders/pk-1")).toHaveLength(2))
  })

  it("otros errores al confirmar no recargan la preparación", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /picking-orders/pk-1": makePickingOrder({ lines: [makePickingLine({ id: "pl-1" })] }),
      "POST /picking-orders/pk-1/lines/pl-1/confirm": () =>
        apiError(409, "concurrency_conflict", "cambió"),
    })
    renderRoute("/preparacion/pk-1")
    await user.click(await screen.findByRole("button", { name: "Confirmar línea 1" }))
    const form = within(await screen.findByRole("form", { name: "Confirmar línea" }))
    await user.click(form.getByRole("button", { name: "Confirmar" }))
    expect(await form.findByText(/Otra operación modificó estos datos/)).toBeInTheDocument()
    expect(api.calls("GET /picking-orders/pk-1")).toHaveLength(1)
  })

  it("invalid_assignee se muestra en el campo Operador", async () => {
    const user = userEvent.setup()
    mockApi({
      "GET /picking-orders/pk-1": makePickingOrder({ status: "PENDING", started_at: null }),
      "GET /picking-orders/pk-1/assignable-users": [{ id: "u-6", full_name: "Olga Operadora" }],
      "POST /picking-orders/pk-1/assign": () =>
        apiError(422, "invalid_assignee", "texto", {
          errors: { json: { assigned_to_id: ["texto"] } },
        }),
    })
    renderRoute("/preparacion/pk-1")
    await user.click(await screen.findByRole("button", { name: "Asignar" }))
    const form = within(await screen.findByRole("form", { name: "Asignar" }))
    const operator = form.getByLabelText("Operador")
    await waitFor(() => expect(within(operator).getAllByRole("option")).toHaveLength(2))
    await user.selectOptions(operator, "u-6")
    await user.click(form.getByRole("button", { name: "Asignar" }))
    expect(
      await form.findByText(/no puede preparar pedidos de este cliente. Elegí otro operador/)
    ).toBeInTheDocument()
    expect(operator).toHaveAttribute("aria-invalid", "true")
  })
})
