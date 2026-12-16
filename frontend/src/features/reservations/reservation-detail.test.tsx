import { screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { apiError, mockApi } from "@/test/fetch-mock"
import { renderRoute } from "@/test/render"
import type { Reservation } from "@/types/reservations"

function makeReservation(overrides: Partial<Reservation> = {}): Reservation {
  return {
    id: "rv-1",
    number: "RES-000001",
    customer_id: "c-1",
    customer_name: "Distribuidora Norte S.A.",
    product_id: "p-1",
    product_sku: "SKU-001",
    product_name: "Agua mineral 500 ml",
    warehouse_id: "w-1",
    warehouse_code: "DEP1",
    lot_id: null,
    lot_code: null,
    quantity: "5.000",
    status: "ACTIVE",
    reference_type: "manual",
    reference_id: "OC-1",
    notes: null,
    allocations: [],
    released_at: null,
    consumed_at: null,
    created_at: "2026-01-10T10:00:00Z",
    updated_at: "2026-01-10T10:00:00Z",
    created_by: null,
    updated_by: null,
    ...overrides,
  }
}

describe("Detalle de reserva", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("una reserva manual activa se puede liberar o consumir", async () => {
    mockApi({ "GET /inventory/reservations/rv-1": makeReservation() })
    renderRoute("/reservas/rv-1")
    expect(await screen.findByRole("button", { name: "Liberar" })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Consumir" })).toBeInTheDocument()
    expect(screen.queryByText("Reserva gestionada por un pedido")).not.toBeInTheDocument()
  })

  it("una reserva de línea de pedido no ofrece liberar ni consumir y avisa", async () => {
    mockApi({
      "GET /inventory/reservations/rv-1": makeReservation({
        reference_type: "order_line",
        reference_id: "ol-1",
      }),
    })
    renderRoute("/reservas/rv-1")
    expect(await screen.findByText("Reserva gestionada por un pedido")).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Liberar" })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Consumir" })).not.toBeInTheDocument()
  })

  it("si el backend responde reservation_managed_by_order lo explica", async () => {
    const user = userEvent.setup()
    mockApi({
      "GET /inventory/reservations/rv-1": makeReservation(),
      "POST /inventory/reservations/rv-1/release": () =>
        apiError(409, "reservation_managed_by_order", "texto del backend"),
    })
    renderRoute("/reservas/rv-1")
    await user.click(await screen.findByRole("button", { name: "Liberar" }))
    const dialog = within(await screen.findByRole("dialog"))
    await user.click(dialog.getByRole("button", { name: "Liberar" }))
    expect(
      await dialog.findByText(/La reserva pertenece a un pedido: se libera o se consume/)
    ).toBeInTheDocument()
  })
})
