import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { makeCustomer, makeLot, makeProduct } from "@/test/catalog-fixtures"
import { apiError, mockApi, page } from "@/test/fetch-mock"
import { jsonResponse, renderRoute } from "@/test/render"

const lotProduct = makeProduct({ tracking_type: "LOT", requires_expiration: true })

describe("Lotes", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("filtra por vencidos y exige vencimiento si el producto lo requiere", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /customers": page([makeCustomer()]),
      "GET /products": page([lotProduct]),
      "GET /lots": page([makeLot({ is_expired: true, expires_on: "2026-01-01" })]),
      "POST /lots": () =>
        apiError(409, "lot_already_exists", "El lote ya existe para el producto."),
    })
    renderRoute("/lotes")

    expect(await screen.findByText("Vencido")).toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText("Filtrar por vencimiento"), "vencidos")
    await waitFor(() =>
      expect(api.calls("GET /lots").some((r) => r.search.includes("expired=true"))).toBe(true)
    )

    await user.click(screen.getByRole("button", { name: "Nuevo lote" }))
    const dialog = within(await screen.findByRole("dialog", { name: "Nuevo lote" }))
    const productSelect = dialog.getByLabelText("Producto")
    await waitFor(() =>
      expect(within(productSelect).getByRole("option", { name: /SKU-001/ })).toBeInTheDocument()
    )
    // El selector solo pide productos activos con seguimiento por lote.
    expect(
      api
        .calls("GET /products")
        .some((r) => r.search.includes("tracking_type=LOT") && r.search.includes("is_active=true"))
    ).toBe(true)
    await user.selectOptions(productSelect, "p-1")
    await user.type(dialog.getByLabelText("Código de lote"), "L-2026-01")
    await user.click(dialog.getByRole("button", { name: "Crear lote" }))
    expect(await dialog.findByText("El producto exige fecha de vencimiento.")).toBeInTheDocument()
    expect(api.calls("POST /lots")).toHaveLength(0)

    await user.type(dialog.getByLabelText("Fecha de vencimiento"), "2027-06-30")
    await user.click(dialog.getByRole("button", { name: "Crear lote" }))
    expect(await dialog.findByText("El lote ya existe para el producto.")).toBeInTheDocument()
    expect(api.calls("POST /lots")[0].body).toEqual({
      product_id: "p-1",
      lot_code: "L-2026-01",
      manufactured_on: null,
      expires_on: "2027-06-30",
      status: "ACTIVE",
      notes: null,
    })
  })

  it("confirma el cambio de estado de un lote", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /customers": page([]),
      "GET /products": page([]),
      "GET /lots": page([makeLot()]),
      "PATCH /lots/l-1": () => jsonResponse(makeLot({ status: "QUARANTINE" })),
    })
    renderRoute("/lotes")
    await user.click(await screen.findByRole("button", { name: "Acciones para el lote L-2026-01" }))
    await user.click(await screen.findByRole("menuitem", { name: "Poner en cuarentena" }))
    const dialog = within(await screen.findByRole("alertdialog"))
    await user.click(dialog.getByRole("button", { name: "Poner en cuarentena" }))

    await waitFor(() => expect(api.calls("PATCH /lots/l-1")).toHaveLength(1))
    expect(api.calls("PATCH /lots/l-1")[0].body).toEqual({ status: "QUARANTINE" })
  })
})
