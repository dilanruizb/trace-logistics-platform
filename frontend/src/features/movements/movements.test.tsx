import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { mockApi, page } from "@/test/fetch-mock"
import { makeMovement } from "@/test/inventory-fixtures"
import { authResponse, jsonResponse, renderRoute } from "@/test/render"

describe("Movimientos", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("filtra por tipo y fechas", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /inventory/movements": page([makeMovement()]),
      "GET /customers": page([]),
      "GET /warehouses": page([]),
      "GET /products": page([]),
    })
    renderRoute("/movimientos")
    expect(await screen.findByRole("link", { name: "MOV-000001" })).toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText("Filtrar por tipo"), "ISSUE")
    await user.type(screen.getByLabelText("Desde"), "2026-12-01")
    await waitFor(() => {
      const search = new URLSearchParams(api.calls("GET /inventory/movements").at(-1)?.search)
      expect(search.get("movement_type")).toBe("ISSUE")
      expect(search.get("date_from")).toBe("2026-12-01")
    })
  })

  it("revierte un movimiento reversible con motivo", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /inventory/movements/m-1": makeMovement(),
      "POST /inventory/movements/m-1/reverse": () =>
        jsonResponse(makeMovement({ id: "m-2", movement_type: "REVERSAL" }), 201),
    })
    renderRoute("/movimientos/m-1")
    await user.click(await screen.findByRole("button", { name: "Revertir" }))
    const dialog = within(await screen.findByRole("dialog"))
    await user.type(dialog.getByLabelText("Motivo"), "Ajuste cargado por error")
    await user.click(dialog.getByRole("button", { name: "Revertir" }))
    await waitFor(() => expect(api.calls("POST /inventory/movements/m-1/reverse")).toHaveLength(1))
    expect(api.calls("POST /inventory/movements/m-1/reverse")[0].body).toEqual({
      reason: "Ajuste cargado por error",
    })
  })

  it("no ofrece revertir recepciones, transferencias ni movimientos ya revertidos", async () => {
    mockApi({ "GET /inventory/movements/m-1": makeMovement({ movement_type: "RECEIPT" }) })
    const { unmount } = renderRoute("/movimientos/m-1")
    expect(await screen.findByRole("heading", { name: "MOV-000001" })).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Revertir" })).not.toBeInTheDocument()
    unmount()
    vi.restoreAllMocks()

    mockApi({ "GET /inventory/movements/m-1": makeMovement({ reversed_by_movement_id: "m-2" }) })
    const second = renderRoute("/movimientos/m-1")
    expect(await screen.findByText("Revertido")).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Revertir" })).not.toBeInTheDocument()
    second.unmount()
    vi.restoreAllMocks()

    // Sin inventory.move tampoco se ofrece.
    mockApi({ "GET /inventory/movements/m-1": makeMovement() })
    renderRoute("/movimientos/m-1", { session: authResponse({ permissions: ["inventory.read"] }) })
    expect(await screen.findByRole("heading", { name: "MOV-000001" })).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Revertir" })).not.toBeInTheDocument()
  })
})
