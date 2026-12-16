import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { resolutionsFor } from "@/features/discrepancies/discrepancy-schema"
import { makeCustomer } from "@/test/catalog-fixtures"
import { apiError, mockApi, page } from "@/test/fetch-mock"
import { makeDiscrepancy, makeWarehouse } from "@/test/inventory-fixtures"
import { authResponse, jsonResponse, renderRoute } from "@/test/render"

const DAMAGED = makeDiscrepancy()
const SHORTAGE = makeDiscrepancy({
  id: "d-2",
  number: "DIF-000002",
  discrepancy_type: "SHORTAGE",
  held_status: null,
  location_id: null,
  location_code: null,
  receipt_id: null,
  receipt_number: null,
})

function optionLabels(select: HTMLElement) {
  return within(select)
    .getAllByRole("option")
    .map((option) => option.textContent)
}

describe("Discrepancias", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("define las resoluciones válidas según el tipo", () => {
    expect(resolutionsFor("SHORTAGE")).toEqual(["ACCEPT_SHORTAGE"])
    for (const type of ["OVERAGE", "DAMAGED", "UNEXPECTED_PRODUCT"] as const) {
      expect(resolutionsFor(type)).toEqual([
        "RELEASE_TO_AVAILABLE",
        "KEEP_BLOCKED",
        "RETURN_TO_SUPPLIER",
        "WRITE_OFF",
      ])
    }
  })

  it("ofrece solo las resoluciones del tipo y envía resolución y observaciones", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /discrepancies": page([DAMAGED, SHORTAGE]),
      "GET /customers": page([makeCustomer()]),
      "GET /warehouses": page([makeWarehouse()]),
      "POST /discrepancies/d-1/resolve": () =>
        jsonResponse(makeDiscrepancy({ status: "RESOLVED", resolution: "RELEASE_TO_AVAILABLE" })),
    })
    renderRoute("/discrepancias")

    // Faltante: solo se acepta.
    await user.click(await screen.findByRole("button", { name: "Resolver DIF-000002" }))
    let dialog = within(await screen.findByRole("dialog", { name: /DIF-000002/ }))
    expect(optionLabels(dialog.getByLabelText("Resolución"))).toEqual(["Aceptar faltante"])
    await user.click(dialog.getByRole("button", { name: "Cancelar" }))
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull())

    // Dañado: las cuatro resoluciones con mercadería retenida, sin "Aceptar faltante".
    await user.click(screen.getByRole("button", { name: "Resolver DIF-000001" }))
    dialog = within(await screen.findByRole("dialog", { name: /DIF-000001/ }))
    const resolution = dialog.getByLabelText("Resolución")
    expect(optionLabels(resolution)).toEqual([
      "Elegí la resolución",
      "Liberar a disponible",
      "Mantener bloqueada",
      "Devolver al proveedor",
      "Dar de baja",
    ])

    await user.click(dialog.getByRole("button", { name: "Resolver" }))
    expect(await dialog.findByText("Elegí la resolución.")).toBeInTheDocument()
    expect(
      dialog.getByText("Las observaciones deben tener al menos 5 caracteres.")
    ).toBeInTheDocument()
    expect(api.calls("POST /discrepancies/d-1/resolve")).toHaveLength(0)

    await user.selectOptions(resolution, "RELEASE_TO_AVAILABLE")
    await user.type(dialog.getByLabelText("Observaciones"), "Revisado con el proveedor")
    await user.click(dialog.getByRole("button", { name: "Resolver" }))

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull())
    expect(api.calls("POST /discrepancies/d-1/resolve")[0].body).toEqual({
      resolution: "RELEASE_TO_AVAILABLE",
      notes: "Revisado con el proveedor",
    })
  })

  it("mantiene el diálogo abierto con el error 409 del backend", async () => {
    const user = userEvent.setup()
    mockApi({
      "GET /discrepancies": page([SHORTAGE]),
      "GET /customers": page([]),
      "GET /warehouses": page([]),
      "POST /discrepancies/d-2/resolve": () =>
        apiError(409, "discrepancy_already_resolved", "La discrepancia ya fue resuelta."),
    })
    renderRoute("/discrepancias")
    await user.click(await screen.findByRole("button", { name: "Resolver DIF-000002" }))
    const dialog = within(await screen.findByRole("dialog"))
    await user.type(dialog.getByLabelText("Observaciones"), "Faltante confirmado")
    await user.click(dialog.getByRole("button", { name: "Resolver" }))
    expect(await dialog.findByText(/La discrepancia ya fue resuelta/)).toBeInTheDocument()
  })

  it("filtra por estado y tipo, y oculta Resolver sin discrepancies.resolve", async () => {
    const user = userEvent.setup()
    const api = mockApi({ "GET /discrepancies": page([DAMAGED]) })
    renderRoute("/discrepancias", {
      session: authResponse({ permissions: ["receipts.read"] }),
    })
    expect(await screen.findByText("DIF-000001")).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /Resolver/ })).not.toBeInTheDocument()
    // Sin warehouses.read ni customers.read no se ofrecen esos filtros.
    expect(screen.queryByLabelText("Filtrar por depósito")).not.toBeInTheDocument()
    expect(screen.queryByLabelText("Filtrar por cliente")).not.toBeInTheDocument()

    await user.selectOptions(screen.getByLabelText("Filtrar por estado"), "OPEN")
    await user.selectOptions(screen.getByLabelText("Filtrar por tipo"), "DAMAGED")
    await waitFor(() => {
      const last = api.calls("GET /discrepancies").at(-1)
      expect(last?.search).toContain("status=OPEN")
      expect(last?.search).toContain("discrepancy_type=DAMAGED")
    })
  })
})
