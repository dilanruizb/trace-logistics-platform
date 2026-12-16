import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { apiError, mockApi } from "@/test/fetch-mock"
import { makeAvailability, makeRequest, makeRequestLine } from "@/test/order-fixtures"
import { renderRoute } from "@/test/render"

const submitted = makeRequest({
  status: "SUBMITTED",
  lines: [
    makeRequestLine({ id: "rl-1", quantity: "10.000" }),
    makeRequestLine({
      id: "rl-2",
      product_id: "p-2",
      product_sku: "SKU-002",
      product_name: "Gaseosa 2 L",
      quantity: "4.000",
    }),
  ],
})

describe("Aprobaciones: errores de cantidades del backend", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("approved_exceeds_requested se muestra en la cantidad de la línea indicada", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /requests/r-1": submitted,
      "GET /availability": { items: [makeAvailability()] },
      "POST /requests/r-1/approve": () =>
        apiError(422, "approved_exceeds_requested", "texto del backend", {
          errors: { json: { lines: { "1": { approved_quantity: ["texto del backend"] } } } },
        }),
    })
    renderRoute("/aprobaciones/r-1")
    const form = within(await screen.findByRole("form", { name: "Decisión de aprobación" }))
    await user.click(form.getByRole("button", { name: "Aprobar" }))
    await waitFor(() => expect(api.calls("POST /requests/r-1/approve")).toHaveLength(1))
    expect(
      await form.findByText("La cantidad aprobada no puede superar la cantidad pedida.")
    ).toBeInTheDocument()
    expect(form.getByLabelText("Cantidad aprobada de SKU-002")).toHaveAttribute(
      "aria-invalid",
      "true"
    )
    expect(form.getByLabelText("Cantidad aprobada de SKU-001")).not.toHaveAttribute(
      "aria-invalid",
      "true"
    )
  })

  it("nothing_approved se muestra junto a las líneas", async () => {
    const user = userEvent.setup()
    mockApi({
      "GET /requests/r-1": submitted,
      "GET /availability": { items: [makeAvailability()] },
      "POST /requests/r-1/approve": () =>
        apiError(422, "nothing_approved", "texto del backend", {
          errors: { json: { lines: ["texto del backend"] } },
        }),
    })
    renderRoute("/aprobaciones/r-1")
    const form = within(await screen.findByRole("form", { name: "Decisión de aprobación" }))
    await user.click(form.getByRole("button", { name: "Aprobar" }))
    expect(await form.findByText(/Todas las cantidades aprobadas son cero/)).toBeInTheDocument()
    expect(form.queryByText("texto del backend")).not.toBeInTheDocument()
  })
})
