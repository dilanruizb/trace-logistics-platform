import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { apiError, mockApi, page } from "@/test/fetch-mock"
import { makeLocation } from "@/test/inventory-fixtures"
import { makeOrder, makeOrderLine, makePickingOrder, makeReadiness } from "@/test/order-fixtures"
import { authResponse, jsonResponse, renderRoute } from "@/test/render"

const partial = makeOrder({
  status: "PARTIALLY_RESERVED",
  lines: [
    makeOrderLine({
      id: "ol-1",
      requested_quantity: "12.000",
      approved_quantity: "10.000",
      reserved_quantity: "6.000",
      picked_quantity: "0.000",
      short_quantity: "0.000",
      pending_quantity: "10.000",
      reservation_id: "res-1",
    }),
    makeOrderLine({
      id: "ol-2",
      product_id: "p-2",
      product_sku: "SKU-002",
      product_name: "Gaseosa 2 L",
      requested_quantity: "3.000",
      approved_quantity: "3.000",
      reserved_quantity: "0.000",
      pending_quantity: "3.000",
      reservation_id: null,
    }),
  ],
  picking_orders: [{ id: "pk-1", number: "PICK-000001", status: "COMPLETED" }],
})

const history = [
  {
    id: "ev-1",
    event_type: "created",
    from_status: null,
    to_status: "PARTIALLY_RESERVED",
    actor: { id: "u-2", full_name: "Sergio Supervisor" },
    notes: "Aprobación de SOL-000001",
    data: {},
    created_at: "2026-12-03T10:00:00Z",
  },
]

function baseRoutes(order = partial) {
  return {
    "GET /orders/o-1": order,
    "GET /orders/o-1/history": { items: history },
    "GET /orders/o-1/dispatch-readiness": makeReadiness(),
  }
}

describe("Pedidos", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("muestra cantidades por línea, reservas, preparaciones, readiness e historial", async () => {
    mockApi(baseRoutes())
    renderRoute("/pedidos/o-1")
    expect(await screen.findByRole("heading", { name: "PED-000001" })).toBeInTheDocument()

    const row = within(screen.getByTestId("order-line-ol-1"))
    const cells = row.getAllByRole("cell").map((cell) => cell.textContent)
    // Pedido, aprobado, reservado, preparado, enviado, devuelto, faltante, pendiente.
    expect(cells.slice(1, 9)).toEqual(["12", "10", "6", "0", "0", "0", "0", "10"])
    expect(row.getByText("Sin stock reservado: 4")).toBeInTheDocument()
    expect(row.getByRole("link", { name: "Ver reserva" })).toHaveAttribute(
      "href",
      "/reservas/res-1"
    )

    expect(screen.getByRole("link", { name: "PICK-000001" })).toHaveAttribute(
      "href",
      "/preparacion/pk-1"
    )
    const checks = within(await screen.findByRole("list", { name: "Controles de despacho" }))
    expect(checks.getByText("El pedido todavía no está preparado.")).toBeInTheDocument()
    expect(screen.getByText("Todavía no está listo para despacho")).toBeInTheDocument()

    const timeline = within(await screen.findByRole("list", { name: "Historial del pedido" }))
    expect(timeline.getByText("Pedido creado")).toBeInTheDocument()
    expect(timeline.getByText("Reservado parcial")).toBeInTheDocument()
    expect(timeline.getByText(/Sergio Supervisor/)).toBeInTheDocument()

    expect(screen.getByRole("button", { name: "Reasignar stock" })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Cerrar faltantes" })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Cancelar pedido" })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Crear orden de preparación" })).toBeInTheDocument()
  })

  it("sin orders.manage ni picking.manage solo consulta", async () => {
    mockApi(baseRoutes())
    renderRoute("/pedidos/o-1", {
      session: authResponse({ permissions: ["orders.read", "picking.read", "inventory.read"] }),
    })
    expect(await screen.findByRole("heading", { name: "PED-000001" })).toBeInTheDocument()
    for (const name of [
      "Reasignar stock",
      "Cerrar faltantes",
      "Cancelar pedido",
      "Crear orden de preparación",
    ]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument()
    }
  })

  it("el usuario de cliente ve cantidades y estado, sin preparación, readiness ni acciones", async () => {
    const api = mockApi(baseRoutes())
    renderRoute("/pedidos/o-1", {
      session: authResponse({
        user_type: "external",
        customer: { id: "c-1", business_name: "Distribuidora Norte S.A." },
        // Aunque tuviera permisos de operación, no opera pedidos.
        permissions: ["orders.read", "orders.manage", "picking.read", "picking.manage"],
      }),
    })
    expect(await screen.findByRole("heading", { name: "PED-000001" })).toBeInTheDocument()
    expect(screen.getByRole("table", { name: "Líneas del pedido" })).toBeInTheDocument()
    expect(screen.queryByText("Órdenes de preparación")).not.toBeInTheDocument()
    expect(screen.queryByText("Listo para despacho")).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Cancelar pedido" })).not.toBeInTheDocument()
    expect(api.calls("GET /orders/o-1/dispatch-readiness")).toHaveLength(0)
    // Sin inventory.read no se enlazan las reservas.
    expect(screen.queryByRole("link", { name: "Ver reserva" })).not.toBeInTheDocument()
  })

  it("reasigna stock e informa las líneas omitidas (skipped)", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      ...baseRoutes(),
      "POST /orders/o-1/allocate": () =>
        jsonResponse({
          ...partial,
          skipped: [
            { line_id: "ol-2", code: "product_inactive", message: "El producto está inactivo." },
          ],
        }),
    })
    renderRoute("/pedidos/o-1")
    await user.click(await screen.findByRole("button", { name: "Reasignar stock" }))
    const confirm = within(await screen.findByRole("alertdialog"))
    await user.click(confirm.getByRole("button", { name: "Reasignar" }))
    await waitFor(() => expect(api.calls("POST /orders/o-1/allocate")).toHaveLength(1))
    const skipped = within(await screen.findByRole("list", { name: "Líneas no reservadas" }))
    expect(skipped.getByText("Gaseosa 2 L: El producto está inactivo.")).toBeInTheDocument()
    expect(screen.getByText(/Una línea no se reservó/)).toBeInTheDocument()
  })

  it("reasignar sin líneas omitidas avisa que se revisen las cantidades", async () => {
    const user = userEvent.setup()
    mockApi({
      ...baseRoutes(),
      "POST /orders/o-1/allocate": () => jsonResponse({ ...partial, skipped: [] }),
    })
    renderRoute("/pedidos/o-1")
    await user.click(await screen.findByRole("button", { name: "Reasignar stock" }))
    const confirm = within(await screen.findByRole("alertdialog"))
    await user.click(confirm.getByRole("button", { name: "Reasignar" }))
    expect(
      await screen.findByText("Reasignación hecha. Revisá las cantidades reservadas.")
    ).toBeInTheDocument()
    expect(screen.queryByRole("list", { name: "Líneas no reservadas" })).not.toBeInTheDocument()
  })

  it("muestra el código del lote pedido en la línea", async () => {
    mockApi(
      baseRoutes(makeOrder({ lines: [makeOrderLine({ lot_id: "lot-1", lot_code: "L-2026-01" })] }))
    )
    renderRoute("/pedidos/o-1")
    const row = within(await screen.findByTestId("order-line-ol-1"))
    expect(row.getByText(/lote L-2026-01/)).toBeInTheDocument()
  })

  it("cierra faltantes por línea con motivo", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      ...baseRoutes(),
      "POST /orders/o-1/close-short": () => jsonResponse(partial),
    })
    renderRoute("/pedidos/o-1")
    await user.click(await screen.findByRole("button", { name: "Cerrar faltantes" }))
    const form = within(await screen.findByRole("form", { name: "Cerrar faltantes" }))
    await user.click(form.getByRole("checkbox", { name: "Cerrar todo lo pendiente sin reservar" }))
    const first = form.getByLabelText("SKU-001 — Agua mineral 500 ml")
    await user.type(first, "5")
    await user.type(form.getByLabelText("Motivo"), "El cliente acepta lo parcial")
    await user.click(form.getByRole("button", { name: "Cerrar faltante" }))
    expect(await form.findByText("La cantidad no puede superar 4.")).toBeInTheDocument()

    await user.clear(first)
    await user.type(first, "4")
    await user.click(form.getByRole("button", { name: "Cerrar faltante" }))
    await waitFor(() => expect(api.calls("POST /orders/o-1/close-short")).toHaveLength(1))
    expect(api.calls("POST /orders/o-1/close-short")[0].body).toEqual({
      reason: "El cliente acepta lo parcial",
      lines: [{ line_id: "ol-1", quantity: "4" }],
    })
  })

  it("cancelar con preparaciones abiertas muestra order_has_open_picking", async () => {
    const user = userEvent.setup()
    mockApi({
      ...baseRoutes(
        makeOrder({
          status: "IN_PICKING",
          picking_orders: [{ id: "pk-1", number: "PICK-000001", status: "IN_PROGRESS" }],
        })
      ),
      "POST /orders/o-1/cancel": () => apiError(409, "order_has_open_picking"),
    })
    renderRoute("/pedidos/o-1")
    await user.click(await screen.findByRole("button", { name: "Cancelar pedido" }))
    const dialog = within(await screen.findByRole("dialog"))
    await user.type(dialog.getByLabelText("Motivo"), "Pedido duplicado")
    await user.click(dialog.getByRole("button", { name: "Cancelar pedido" }))
    expect(await dialog.findByText(/tiene órdenes de preparación abiertas/)).toBeInTheDocument()
  })

  it("crea la orden de preparación en una ubicación de despacho del depósito", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      ...baseRoutes(),
      "GET /locations": page([
        makeLocation({
          id: "loc-d",
          special_purpose: "DISPATCH",
          code: "DESP",
          full_code: "DEP1/DESP",
          name: "Despacho",
        }),
        makeLocation({
          id: "loc-x",
          special_purpose: "DISPATCH",
          code: "DESP2",
          full_code: "DEP1/DESP2",
          name: null,
          inbound_blocked: true,
        }),
      ]),
      "POST /orders/o-1/picking-orders": () => jsonResponse(makePickingOrder(), 201),
      "GET /picking-orders/pk-1": makePickingOrder(),
    })
    renderRoute("/pedidos/o-1")
    await user.click(await screen.findByRole("button", { name: "Crear orden de preparación" }))
    const form = within(await screen.findByRole("form", { name: "Nueva orden de preparación" }))
    const staging = form.getByLabelText("Ubicación de despacho")
    // La bloqueada para entrada no se ofrece.
    await waitFor(() => expect(within(staging).getAllByRole("option")).toHaveLength(2))
    const query = new URLSearchParams(api.calls("GET /locations")[0].search)
    expect(query.get("warehouse_id")).toBe("w-1")
    expect(query.get("special_purpose")).toBe("DISPATCH")
    await user.selectOptions(staging, "loc-d")
    await user.click(form.getByRole("button", { name: "Crear orden de preparación" }))
    await waitFor(() => expect(api.calls("POST /orders/o-1/picking-orders")).toHaveLength(1))
    // El operador se asigna luego, desde el detalle (candidatos por preparación).
    expect(api.calls("POST /orders/o-1/picking-orders")[0].body).toEqual({
      staging_location_id: "loc-d",
    })
    expect(await screen.findByRole("heading", { name: "PICK-000001" })).toBeInTheDocument()
    expect(api.calls("GET /users")).toHaveLength(0)
  })

  it("lista pedidos con filtro de estado", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /orders": page([makeOrder({ status: "PICKED", ready_for_dispatch: true })]),
      "GET /customers": page([]),
      "GET /warehouses": page([]),
    })
    renderRoute("/pedidos")
    expect(await screen.findByRole("link", { name: "PED-000001" })).toHaveAttribute(
      "href",
      "/pedidos/o-1"
    )
    expect(screen.getAllByText("Listo para despacho").length).toBeGreaterThan(0)
    await user.selectOptions(screen.getByLabelText("Filtrar por estado"), "BACKORDERED")
    await waitFor(() =>
      expect(new URLSearchParams(api.calls("GET /orders").at(-1)!.search).get("status")).toBe(
        "BACKORDERED"
      )
    )
  })
})
