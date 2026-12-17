import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { makeCustomer, makeProduct } from "@/test/catalog-fixtures"
import { apiError, mockApi, page } from "@/test/fetch-mock"
import { makeBalance, makeLocation, makeMovement, makeWarehouse } from "@/test/inventory-fixtures"
import { authResponse, jsonResponse, renderRoute } from "@/test/render"

const EXTERNAL = {
  user_type: "external" as const,
  customer: { id: "c-1", business_name: "Distribuidora Norte S.A." },
  roles: [{ id: 10, name: "CUSTOMER_USER", customer_id: "c-1" }],
  permissions: ["inventory.read", "products.read", "receipts.read", "warehouses.read"],
}

function inventoryApi(overrides: Record<string, unknown> = {}) {
  return mockApi({
    "GET /inventory/balances": page([
      makeBalance(),
      makeBalance({
        id: "b-2",
        stock_status: "IN_TRANSIT",
        location_code: "DEP2/REC",
        reserved_quantity: "0.000",
        available_quantity: "0.000",
      }),
    ]),
    "GET /inventory/summary": page([]),
    "GET /customers": page([makeCustomer()]),
    "GET /warehouses": page([makeWarehouse()]),
    "GET /products": page([makeProduct()]),
    "GET /locations": page([makeLocation({ id: "loc-1", full_code: "DEP1/A/01" })]),
    ...overrides,
  })
}

describe("Inventario", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("muestra el resumen por cliente, producto y depósito con las seis cantidades", async () => {
    const api = inventoryApi({
      "GET /inventory/summary": page([
        {
          customer_id: "c-1",
          customer_name: "Distribuidora Norte S.A.",
          product_id: "p-1",
          product_sku: "SKU-001",
          product_name: "Agua mineral 500 ml",
          unit_of_measure: "UNIT",
          warehouse_id: "w-1",
          warehouse_code: "DEP1",
          physical_quantity: "15.000",
          available_quantity: "8.000",
          reserved_quantity: "2.000",
          blocked_quantity: "3.000",
          inspection_quantity: "2.000",
          in_transit_quantity: "4.000",
          outbound_in_transit_quantity: "1.000",
        },
      ]),
    })
    renderRoute("/inventario")
    await screen.findByRole("button", { name: "Agua mineral 500 ml" })
    const table = screen.getByRole("table", { name: "Resumen de inventario" })
    const row = within(table).getAllByRole("row")[1]
    expect(
      within(row)
        .getAllByRole("cell")
        .map((cell) => cell.textContent)
    ).toEqual([
      "Agua mineral 500 mlSKU-001 · UNIT",
      "Distribuidora Norte S.A.",
      "DEP1",
      "15",
      "8",
      "2",
      "3",
      "2",
      "4",
      "1",
    ])

    // Desde el resumen se pasa a los saldos detallados de ese producto.
    await userEvent.setup().click(screen.getByRole("button", { name: "Agua mineral 500 ml" }))
    expect(await screen.findByRole("table", { name: "Saldos de inventario" })).toBeInTheDocument()
    const search = new URLSearchParams(api.calls("GET /inventory/balances").at(-1)?.search)
    expect(search.get("product_id")).toBe("p-1")
    expect(search.get("customer_id")).toBe("c-1")
    expect(search.get("warehouse_id")).toBe("w-1")
  })

  it("filtra los saldos por depósito, ubicación, estado y saldos en cero", async () => {
    const user = userEvent.setup()
    const api = inventoryApi()
    renderRoute("/inventario?vista=saldos")

    expect(await screen.findByRole("table", { name: "Saldos de inventario" })).toBeInTheDocument()
    expect(screen.getByLabelText("Filtrar por ubicación")).toBeDisabled()

    const warehouse = screen.getByLabelText("Filtrar por depósito")
    await waitFor(() => expect(within(warehouse).getAllByRole("option")).toHaveLength(2))
    await user.selectOptions(warehouse, "w-1")
    const location = screen.getByLabelText("Filtrar por ubicación")
    await waitFor(() => expect(location).toBeEnabled())
    await waitFor(() => expect(within(location).getAllByRole("option")).toHaveLength(2))
    await user.selectOptions(location, "loc-1")
    await user.selectOptions(screen.getByLabelText("Filtrar por estado"), "BLOCKED")
    await user.selectOptions(screen.getByLabelText("Saldos en cero"), "si")

    await waitFor(() => {
      const search = new URLSearchParams(api.calls("GET /inventory/balances").at(-1)?.search)
      expect(search.get("warehouse_id")).toBe("w-1")
      expect(search.get("location_id")).toBe("loc-1")
      expect(search.get("stock_status")).toBe("BLOCKED")
      expect(search.get("include_zero")).toBe("true")
    })
  })

  it("registra un ajuste con signo desde un saldo", async () => {
    const user = userEvent.setup()
    const api = inventoryApi({
      "POST /inventory/adjustments": () => jsonResponse([makeMovement()], 201),
    })
    renderRoute("/inventario?vista=saldos")

    await user.click(
      await screen.findByRole("button", { name: "Operaciones para SKU-001 en DEP1/A/01" })
    )
    expect(
      await screen.findByRole("menuitem", { name: "Cambiar de ubicación" })
    ).toBeInTheDocument()
    expect(screen.getByRole("menuitem", { name: "Cambiar estado" })).toBeInTheDocument()
    expect(screen.getByRole("menuitem", { name: "Registrar egreso" })).toBeInTheDocument()
    await user.click(screen.getByRole("menuitem", { name: "Registrar ajuste" }))

    const dialog = within(await screen.findByRole("dialog", { name: "Registrar ajuste" }))
    await user.type(dialog.getByLabelText("Diferencia (con signo)"), "0,5")
    await user.type(dialog.getByLabelText("Motivo"), "Rotura")
    await user.click(dialog.getByRole("button", { name: "Registrar ajuste" }))
    expect(await dialog.findByText("La cantidad debe ser un número entero.")).toBeInTheDocument()

    await user.clear(dialog.getByLabelText("Diferencia (con signo)"))
    await user.type(dialog.getByLabelText("Diferencia (con signo)"), "-2")
    await user.click(dialog.getByRole("button", { name: "Registrar ajuste" }))
    await waitFor(() => expect(api.calls("POST /inventory/adjustments")).toHaveLength(1))
    expect(api.calls("POST /inventory/adjustments")[0].body).toEqual({
      customer_id: "c-1",
      product_id: "p-1",
      lot_id: null,
      serial_id: null,
      location_id: "loc-1",
      stock_status: "AVAILABLE",
      quantity_delta: "-2",
      reason: "Rotura",
    })
  })

  it("muestra el disponible del backend cuando falta stock (409 insufficient_stock)", async () => {
    const user = userEvent.setup()
    inventoryApi({
      "POST /inventory/issues": () =>
        apiError(409, "insufficient_stock", "No hay existencia suficiente.", {
          available: "1.000",
          requested: "3.000",
        }),
    })
    renderRoute("/inventario?vista=saldos")
    await user.click(
      await screen.findByRole("button", { name: "Operaciones para SKU-001 en DEP1/A/01" })
    )
    await user.click(await screen.findByRole("menuitem", { name: "Registrar egreso" }))
    const dialog = within(await screen.findByRole("dialog", { name: "Registrar egreso" }))
    await user.type(dialog.getByLabelText("Cantidad"), "3")
    await user.type(dialog.getByLabelText("Motivo"), "Venta mostrador")
    await user.click(dialog.getByRole("button", { name: "Registrar egreso" }))
    expect(
      await dialog.findByText(
        "No hay existencia disponible suficiente. Disponible: 1 · Solicitado: 3."
      )
    ).toBeInTheDocument()
    expect(dialog.getByLabelText("Cantidad")).toHaveAttribute("aria-invalid", "true")
  })

  it("no ofrece operaciones a un usuario de solo lectura ni sobre saldos en tránsito", async () => {
    inventoryApi()
    renderRoute("/inventario?vista=saldos", {
      session: authResponse({ permissions: ["inventory.read", "warehouses.read"] }),
    })
    expect(await screen.findByRole("table", { name: "Saldos de inventario" })).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /Operaciones para/ })).not.toBeInTheDocument()
    expect(screen.queryByRole("columnheader", { name: "Operaciones" })).not.toBeInTheDocument()
  })

  it("un usuario de cliente solo lee: sin operaciones ni filtros de depósito o cliente", async () => {
    const api = inventoryApi()
    renderRoute("/inventario?vista=saldos", { session: authResponse(EXTERNAL) })
    const table = await screen.findByRole("table", { name: "Saldos de inventario" })
    expect(within(table).queryByRole("columnheader", { name: "Cliente" })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /Operaciones para/ })).not.toBeInTheDocument()
    expect(screen.queryByLabelText("Filtrar por depósito")).not.toBeInTheDocument()
    expect(screen.queryByLabelText("Filtrar por cliente")).not.toBeInTheDocument()
    expect(api.calls("GET /warehouses")).toHaveLength(0)
  })
})
