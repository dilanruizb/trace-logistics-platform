import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { makeLot } from "@/test/catalog-fixtures"
import { apiError, mockApi, page } from "@/test/fetch-mock"
import { makeOrder, makeOrderLine } from "@/test/order-fixtures"
import { authResponse, jsonResponse, renderRoute } from "@/test/render"
import { makeCarrier, makeShipment, makeTrackingEvent } from "@/test/shipment-fixtures"

const EXTERNAL_BASE = {
  user_type: "external" as const,
  customer: { id: "c-1", business_name: "Distribuidora Norte S.A." },
}

const timeline = {
  items: [
    makeTrackingEvent({ id: "te-1", status: "PENDING" }),
    makeTrackingEvent({
      id: "te-2",
      status: "IN_TRANSIT",
      occurred_at: "2026-12-11T10:00:00Z",
      location_text: "Centro de distribución Rosario",
      notes: "Salió a ruta",
      source: "CARRIER_USER",
      recorded_by: { id: "u-5", full_name: "Cora Chofer" },
    }),
  ],
}

function shipmentApi(shipment = makeShipment(), extra: Parameters<typeof mockApi>[0] = {}) {
  return mockApi({
    [`GET /shipments/${shipment.id}`]: shipment,
    [`GET /shipments/${shipment.id}/tracking`]: timeline,
    ...extra,
  })
}

describe("Envíos: detalle y acciones según estado", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("pendiente: muestra destino, paquetes con ítems y las acciones de armado", async () => {
    shipmentApi()
    renderRoute("/envios/sh-1")
    expect(await screen.findByRole("heading", { name: "ENV-000001" })).toBeInTheDocument()
    expect(screen.getByText("Kiosco Centro")).toBeInTheDocument()
    const pack = within(screen.getByRole("listitem", { name: "Paquete BUL-000001" }))
    expect(pack.getByText(/SKU-001/)).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Marcar listo" })).toBeEnabled()
    expect(screen.getByRole("button", { name: "Cancelar envío" })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Agregar paquete" })).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Reabrir" })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Devolver" })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Registrar evento" })).not.toBeInTheDocument()
  })

  it("sin paquetes no deja marcar listo", async () => {
    shipmentApi(makeShipment({ packages: [], packages_count: 0, total_weight_kg: "0.000" }))
    renderRoute("/envios/sh-1")
    expect(await screen.findByRole("button", { name: "Marcar listo" })).toBeDisabled()
  })

  it("marca listo con confirmación", async () => {
    const user = userEvent.setup()
    const api = shipmentApi(makeShipment(), {
      "POST /shipments/sh-1/mark-ready": () => jsonResponse(makeShipment({ status: "READY" })),
    })
    renderRoute("/envios/sh-1")
    await user.click(await screen.findByRole("button", { name: "Marcar listo" }))
    const dialog = within(await screen.findByRole("alertdialog"))
    await user.click(dialog.getByRole("button", { name: "Marcar preparado" }))
    await waitFor(() => expect(api.calls("POST /shipments/sh-1/mark-ready")).toHaveLength(1))
  })

  it("preparado: reabrir y cancelar con motivo; no se editan los paquetes", async () => {
    const user = userEvent.setup()
    const api = shipmentApi(makeShipment({ status: "READY" }), {
      "POST /shipments/sh-1/cancel": () =>
        jsonResponse(makeShipment({ status: "CANCELLED", cancelled_reason: "Error de carga" })),
    })
    renderRoute("/envios/sh-1")
    expect(await screen.findByRole("button", { name: "Reabrir" })).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Marcar listo" })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Agregar paquete" })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Editar BUL-000001" })).not.toBeInTheDocument()

    await user.click(screen.getByRole("button", { name: "Cancelar envío" }))
    const form = within(await screen.findByRole("form", { name: /Cancelar ENV-000001/ }))
    await user.click(form.getByRole("button", { name: "Cancelar envío" }))
    expect(await form.findByText("Ingresá el motivo.")).toBeInTheDocument()
    await user.type(form.getByLabelText("Motivo"), "Error de carga")
    await user.click(form.getByRole("button", { name: "Cancelar envío" }))
    await waitFor(() => expect(api.calls("POST /shipments/sh-1/cancel")).toHaveLength(1))
    expect(api.calls("POST /shipments/sh-1/cancel")[0].body).toEqual({ reason: "Error de carga" })
  })

  it("despachado: línea de tiempo, evento permitido y devolución a RETURNS con motivo", async () => {
    const user = userEvent.setup()
    const api = shipmentApi(
      makeShipment({ status: "DISPATCHED", dispatched_at: "2026-12-10T12:00:00Z" }),
      {
        "POST /shipments/sh-1/tracking-events": () => jsonResponse(makeTrackingEvent(), 201),
        "GET /locations": page([
          {
            id: "loc-r",
            full_code: "DEP1/DEV",
            name: "DEVOLUCIONES",
            is_active: true,
            inbound_blocked: false,
          },
        ]),
        "POST /shipments/sh-1/return": () => jsonResponse(makeShipment({ status: "RETURNED" })),
      }
    )
    renderRoute("/envios/sh-1")
    const events = within(await screen.findByRole("list", { name: "Seguimiento" }))
    expect(events.getAllByRole("listitem")).toHaveLength(2)
    // La ubicación se muestra como declarada y sin verificar.
    expect(
      events.getByText(/Ubicación declarada: Centro de distribución Rosario/)
    ).toBeInTheDocument()
    expect(events.getByText("(sin verificar)")).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Cancelar envío" })).not.toBeInTheDocument()

    await user.click(screen.getByRole("button", { name: "Registrar evento" }))
    const eventForm = within(await screen.findByRole("form", { name: "Evento de seguimiento" }))
    const type = eventForm.getByLabelText("Tipo de evento")
    // Solo la transición válida desde DISPATCHED (además de la nota).
    expect(
      within(type)
        .getAllByRole("option")
        .map((o) => o.textContent)
    ).toEqual(["Nota (sin cambio de estado)", "Pasa a En tránsito"])
    await user.selectOptions(type, "IN_TRANSIT")
    await user.type(eventForm.getByLabelText("Ubicación declarada"), "Rosario")
    await user.click(eventForm.getByRole("button", { name: "Registrar evento" }))
    await waitFor(() => expect(api.calls("POST /shipments/sh-1/tracking-events")).toHaveLength(1))
    expect(api.calls("POST /shipments/sh-1/tracking-events")[0].body).toEqual({
      status: "IN_TRANSIT",
      occurred_at: null,
      location_text: "Rosario",
      notes: null,
    })

    await user.click(screen.getByRole("button", { name: "Devolver" }))
    const returnForm = within(await screen.findByRole("form", { name: "Devolver envío" }))
    await user.click(returnForm.getByRole("button", { name: "Registrar devolución" }))
    expect(await returnForm.findByText("Elegí la ubicación de devoluciones.")).toBeInTheDocument()
    await user.selectOptions(returnForm.getByLabelText(/Ubicación de devoluciones/), "loc-r")
    await user.type(returnForm.getByLabelText(/Motivo/), "Destinatario ausente")
    await user.click(returnForm.getByRole("button", { name: "Registrar devolución" }))
    await waitFor(() => expect(api.calls("POST /shipments/sh-1/return")).toHaveLength(1))
    expect(api.calls("POST /shipments/sh-1/return")[0].body).toEqual({
      location_id: "loc-r",
      reason: "Destinatario ausente",
      notes: null,
    })
    expect(api.calls("GET /locations")[0].search).toContain("special_purpose=RETURNS")
  })

  it("una nota exige texto y una transición inválida muestra el error del backend", async () => {
    const user = userEvent.setup()
    shipmentApi(makeShipment({ status: "IN_TRANSIT" }), {
      "POST /shipments/sh-1/tracking-events": () => apiError(409, "invalid_shipment_transition"),
    })
    renderRoute("/envios/sh-1")
    await user.click(await screen.findByRole("button", { name: "Registrar evento" }))
    const form = within(await screen.findByRole("form", { name: "Evento de seguimiento" }))
    await user.click(form.getByRole("button", { name: "Registrar evento" }))
    expect(await form.findByText("Escribí la nota.")).toBeInTheDocument()
    await user.selectOptions(form.getByLabelText("Tipo de evento"), "OUT_FOR_DELIVERY")
    await user.click(form.getByRole("button", { name: "Registrar evento" }))
    expect(await form.findByText(/no puede pasar a ese estado/)).toBeInTheDocument()
  })

  it("muestra el enlace de seguimiento solo si es http(s)", async () => {
    shipmentApi(
      makeShipment({ status: "IN_TRANSIT", tracking_url: "https://sur.example/seguimiento?c=1" })
    )
    renderRoute("/envios/sh-1")
    const link = await screen.findByRole("link", { name: /Ver en el transportista/ })
    expect(link).toHaveAttribute("href", "https://sur.example/seguimiento?c=1")
    expect(link).toHaveAttribute("rel", expect.stringContaining("noopener"))
  })
})

describe("Envíos: usuarios de cliente y de transportista", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("el usuario de cliente ve su envío y seguimiento sin acciones ni datos internos", async () => {
    shipmentApi(
      makeShipment({ status: "READY", dispatch_id: "d-1", dispatch_number: "DSP-000001" })
    )
    renderRoute("/envios/sh-1", {
      session: authResponse({ ...EXTERNAL_BASE, permissions: ["shipments.read", "orders.read"] }),
    })
    expect(await screen.findByRole("heading", { name: "ENV-000001" })).toBeInTheDocument()
    for (const name of [
      "Reabrir",
      "Cancelar envío",
      "Devolver",
      "Registrar evento",
      "Referencia externa",
      "Agregar paquete",
    ]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument()
    }
    expect(screen.queryByText("Depósito")).not.toBeInTheDocument()
    // El despacho es interno: sin enlace.
    expect(screen.queryByRole("link", { name: "DSP-000001" })).not.toBeInTheDocument()
    expect(await screen.findByRole("list", { name: "Seguimiento" })).toBeInTheDocument()
  })

  it("el usuario de cliente no entra a despachos ni transportistas y no ve esos menús", async () => {
    const api = mockApi({ "GET /shipments": page([makeShipment()]) })
    const session = authResponse({
      ...EXTERNAL_BASE,
      permissions: ["shipments.read", "carriers.read", "orders.read"],
    })
    const { router } = renderRoute("/envios", { session })
    await screen.findByRole("table", { name: "Envíos" })
    const nav = screen.getAllByRole("navigation", { name: "Navegación principal" })[0]
    expect(within(nav).getByRole("link", { name: /Envíos/ })).toBeInTheDocument()
    expect(within(nav).queryByRole("link", { name: /Despachos/ })).not.toBeInTheDocument()
    expect(within(nav).queryByRole("link", { name: /Transportistas/ })).not.toBeInTheDocument()
    // Sin filtros de transportista/depósito para externos.
    expect(screen.queryByLabelText("Filtrar por transportista")).not.toBeInTheDocument()
    expect(api.calls("GET /carriers")).toHaveLength(0)

    await router.navigate("/despachos")
    expect(await screen.findByText("Error 403")).toBeInTheDocument()
    expect(api.calls("GET /dispatches")).toHaveLength(0)
  })

  it("el usuario transportista registra eventos pero no gestiona el envío", async () => {
    shipmentApi(makeShipment({ status: "DISPATCHED" }))
    renderRoute("/envios/sh-1", {
      session: authResponse({
        user_type: "external",
        customer: null,
        roles: [{ id: 9, name: "CARRIER", customer_id: null }],
        permissions: ["shipments.read", "shipments.track"],
      }),
    })
    expect(await screen.findByRole("button", { name: "Registrar evento" })).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Devolver" })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Cancelar envío" })).not.toBeInTheDocument()
    const nav = screen.getAllByRole("navigation", { name: "Navegación principal" })[0]
    expect(within(nav).queryByRole("link", { name: /Despachos/ })).not.toBeInTheDocument()
    expect(within(nav).queryByRole("link", { name: /Pedidos/ })).not.toBeInTheDocument()
  })
})

describe("Envíos: lista y búsqueda por seguimiento", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("filtra por estado, transportista y búsqueda con los parámetros del contrato", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /shipments": page([makeShipment(), makeShipment({ id: "sh-2", number: "ENV-000002" })]),
      "GET /carriers": page([makeCarrier()]),
      "GET /warehouses": page([]),
      "GET /customers": page([]),
    })
    renderRoute("/envios")
    const table = await screen.findByRole("table", { name: "Envíos" })
    expect(await within(table).findByRole("link", { name: "ENV-000002" })).toHaveAttribute(
      "href",
      "/envios/sh-2"
    )
    await screen.findByRole("option", { name: "Transportes del Sur S.A." })
    await user.selectOptions(screen.getByLabelText("Filtrar por estado"), "READY")
    await user.selectOptions(screen.getByLabelText("Filtrar por transportista"), "ca-1")
    await waitFor(() => {
      const search = new URLSearchParams(api.calls("GET /shipments").at(-1)?.search)
      expect(search.get("status")).toBe("READY")
      expect(search.get("carrier_id")).toBe("ca-1")
    })
  })

  it("busca por código de seguimiento y muestra el resultado con su línea de tiempo", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /shipments/by-tracking/TRC7K3M9PQ2X": makeShipment({ status: "IN_TRANSIT" }),
      "GET /shipments/sh-1/tracking": timeline,
      "GET /shipments": page([]),
    })
    renderRoute("/envios")
    await screen.findByRole("heading", { name: "Envíos" })
    await user.type(screen.getByLabelText("Código de seguimiento"), "trc7k3m9pq2x")
    await user.click(screen.getByRole("button", { name: "Buscar" }))
    expect(await screen.findByRole("heading", { name: "Seguimiento" })).toBeInTheDocument()
    expect(await screen.findByRole("list", { name: "Seguimiento" })).toBeInTheDocument()
    expect(api.calls("GET /shipments/by-tracking/TRC7K3M9PQ2X")).toHaveLength(1)
  })

  it("un código inexistente se informa sin mostrar datos", async () => {
    mockApi({ "GET /shipments/by-tracking/NOEXISTE": () => apiError(404, "not_found") })
    renderRoute("/seguimiento/NOEXISTE")
    expect(await screen.findByText("No encontramos un envío con ese código.")).toBeInTheDocument()
  })
})

describe("Envíos: formulario de paquetes", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  const order = makeOrder({
    lines: [
      makeOrderLine({ id: "ol-1", picked_quantity: "10.000", shipped_quantity: "0.000" }),
      makeOrderLine({
        id: "ol-2",
        product_id: "p-2",
        product_sku: "SKU-002",
        product_name: "Gaseosa 1 L",
        tracking_type: "LOT",
        picked_quantity: "6.000",
      }),
    ],
  })

  function packageApi(extra: Parameters<typeof mockApi>[0] = {}) {
    return shipmentApi(makeShipment({ packages: [], packages_count: 0 }), {
      "GET /orders/o-1": order,
      "GET /shipments": page([
        makeShipment({
          id: "sh-9",
          status: "READY",
          items_summary: [
            {
              order_line_id: "ol-1",
              product_id: "p-1",
              product_sku: "SKU-001",
              product_name: "x",
              quantity: "3.000",
            },
          ],
        }),
      ]),
      "GET /lots": page([makeLot({ id: "l-7", lot_code: "L-77", product_id: "p-2" })]),
      ...extra,
    })
  }

  async function openForm(user: ReturnType<typeof userEvent.setup>) {
    await user.click(await screen.findByRole("button", { name: "Agregar paquete" }))
    const form = within(await screen.findByRole("form", { name: "Nuevo paquete" }))
    await screen.findByRole("option", { name: /SKU-001.*empacable 7/ })
    return form
  }

  it("muestra lo empacable por línea y valida peso, línea y cantidad antes de enviar", async () => {
    const user = userEvent.setup()
    const api = packageApi()
    renderRoute("/envios/sh-1")
    const form = await openForm(user)
    await user.click(form.getByRole("button", { name: "Agregar paquete" }))
    expect(await form.findByText("Ingresá el peso.")).toBeInTheDocument()
    expect(form.getByText("Elegí la línea del pedido.")).toBeInTheDocument()

    await user.type(form.getByLabelText(/Peso/), "5,5")
    await user.selectOptions(form.getByLabelText("Línea del pedido"), "ol-1")
    await user.type(form.getByLabelText(/Cantidad/), "8")
    await user.click(form.getByRole("button", { name: "Agregar paquete" }))
    expect(await form.findByText("La cantidad no puede superar 7.")).toBeInTheDocument()
    expect(api.calls("POST /shipments/sh-1/packages")).toHaveLength(0)
  })

  it("envía peso, dimensiones y el ítem con su cantidad", async () => {
    const user = userEvent.setup()
    const api = packageApi({ "POST /shipments/sh-1/packages": () => jsonResponse({}, 201) })
    renderRoute("/envios/sh-1")
    const form = await openForm(user)
    await user.type(form.getByLabelText(/Peso/), "5,5")
    await user.type(form.getByLabelText("Largo (cm)"), "40")
    await user.type(form.getByLabelText("Ancho (cm)"), "30")
    await user.type(form.getByLabelText("Alto (cm)"), "20")
    await user.selectOptions(form.getByLabelText("Línea del pedido"), "ol-1")
    await user.type(form.getByLabelText(/Cantidad/), "4")
    await user.click(form.getByRole("button", { name: "Agregar paquete" }))
    await waitFor(() => expect(api.calls("POST /shipments/sh-1/packages")).toHaveLength(1))
    expect(api.calls("POST /shipments/sh-1/packages")[0].body).toEqual({
      package_type: "BOX",
      weight_kg: "5.5",
      length_cm: "40",
      width_cm: "30",
      height_cm: "20",
      label: null,
      items: [{ order_line_id: "ol-1", lot_id: null, serial_id: null, quantity: "4" }],
    })
  })

  it("las líneas con lote piden el lote y lo envían", async () => {
    const user = userEvent.setup()
    const api = packageApi({ "POST /shipments/sh-1/packages": () => jsonResponse({}, 201) })
    renderRoute("/envios/sh-1")
    const form = await openForm(user)
    await user.type(form.getByLabelText(/Peso/), "2")
    await user.selectOptions(form.getByLabelText("Línea del pedido"), "ol-2")
    await user.type(form.getByLabelText(/Cantidad/), "2")
    await user.click(form.getByRole("button", { name: "Agregar paquete" }))
    expect(await form.findByText("Elegí el lote.")).toBeInTheDocument()
    await screen.findByRole("option", { name: "L-77" })
    await user.selectOptions(form.getByLabelText(/Lote/), "l-7")
    await user.click(form.getByRole("button", { name: "Agregar paquete" }))
    await waitFor(() => expect(api.calls("POST /shipments/sh-1/packages")).toHaveLength(1))
    expect(
      (api.calls("POST /shipments/sh-1/packages")[0].body as { items: unknown[] }).items
    ).toEqual([{ order_line_id: "ol-2", lot_id: "l-7", serial_id: null, quantity: "2" }])
  })

  it("muestra los errores del backend: peso del servicio y stock no está en despacho", async () => {
    const user = userEvent.setup()
    packageApi({
      "POST /shipments/sh-1/packages": () => apiError(409, "service_weight_exceeded"),
    })
    renderRoute("/envios/sh-1")
    const form = await openForm(user)
    await user.type(form.getByLabelText(/Peso/), "99")
    await user.selectOptions(form.getByLabelText("Línea del pedido"), "ol-1")
    await user.type(form.getByLabelText(/Cantidad/), "1")
    await user.click(form.getByRole("button", { name: "Agregar paquete" }))
    expect(await form.findByText(/supera el máximo del servicio/)).toBeInTheDocument()
  })

  it("quita un paquete con confirmación", async () => {
    const user = userEvent.setup()
    const api = shipmentApi(makeShipment(), {
      "POST /shipments/sh-1/packages/pk-1/remove": () => jsonResponse({}),
    })
    renderRoute("/envios/sh-1")
    await user.click(await screen.findByRole("button", { name: "Quitar BUL-000001" }))
    const dialog = within(await screen.findByRole("alertdialog"))
    await user.click(dialog.getByRole("button", { name: "Quitar paquete" }))
    await waitFor(() =>
      expect(api.calls("POST /shipments/sh-1/packages/pk-1/remove")).toHaveLength(1)
    )
  })
})

describe("Pedido y envíos", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("el pedido muestra enviado/devuelto, sus envíos y permite crear el envío", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /orders/o-1": makeOrder({
        status: "PARTIALLY_SHIPPED",
        ready_for_dispatch: true,
        shipments: [
          { id: "sh-1", number: "ENV-000001", tracking_code: "TRC7K3M9PQ2X", status: "DISPATCHED" },
        ],
        lines: [
          makeOrderLine({
            picked_quantity: "10.000",
            shipped_quantity: "4.000",
            returned_quantity: "1.000",
          }),
        ],
      }),
      "GET /orders/o-1/history": { items: [] },
      "GET /orders/o-1/dispatch-readiness": { ready: true, checks: [] },
      "GET /carriers": page([makeCarrier()]),
      "POST /orders/o-1/shipments": () => jsonResponse(makeShipment(), 201),
      "GET /shipments/sh-1": makeShipment(),
      "GET /shipments/sh-1/tracking": { items: [] },
    })
    renderRoute("/pedidos/o-1")
    expect(await screen.findByText("Despachado parcial")).toBeInTheDocument()
    const line = within(screen.getByTestId("order-line-ol-1"))
    expect(
      line
        .getAllByRole("cell")
        .map((c) => c.textContent)
        .slice(1, 7)
    ).toEqual(["10", "10", "10", "10", "4", "1"])
    expect(screen.getByRole("link", { name: "ENV-000001" })).toHaveAttribute("href", "/envios/sh-1")

    await user.click(screen.getByRole("button", { name: "Crear envío" }))
    const form = within(await screen.findByRole("form", { name: "Envío" }))
    await screen.findByRole("option", { name: "Transportes del Sur S.A." })
    await user.click(form.getByRole("button", { name: "Crear envío" }))
    expect(await form.findByText("Elegí el transportista.")).toBeInTheDocument()
    await user.selectOptions(form.getByLabelText(/Transportista/), "ca-1")
    await user.selectOptions(form.getByLabelText(/Servicio/), "cs-1")
    await user.type(form.getByLabelText(/Destinatario/), "Kiosco Centro")
    await user.type(form.getByLabelText(/Dirección/), "San Martín 100")
    await user.click(form.getByRole("button", { name: "Crear envío" }))
    await waitFor(() => expect(api.calls("POST /orders/o-1/shipments")).toHaveLength(1))
    expect(api.calls("POST /orders/o-1/shipments")[0].body).toMatchObject({
      carrier_id: "ca-1",
      carrier_service_id: "cs-1",
      destination: { recipient_name: "Kiosco Centro", address: "San Martín 100" },
    })
    expect(await screen.findByRole("heading", { name: "ENV-000001" })).toBeInTheDocument()
  })

  it("sin shipments.manage o con el pedido sin preparar no hay botón Crear envío", async () => {
    mockApi({
      "GET /orders/o-1": makeOrder({ status: "PICKED", ready_for_dispatch: true }),
      "GET /orders/o-1/history": { items: [] },
      "GET /orders/o-1/dispatch-readiness": { ready: true, checks: [] },
    })
    renderRoute("/pedidos/o-1", {
      session: authResponse({ permissions: ["orders.read", "shipments.read"] }),
    })
    await screen.findByRole("heading", { name: "PED-000001" })
    expect(screen.queryByRole("button", { name: "Crear envío" })).not.toBeInTheDocument()
  })

  it("destino fuera de cobertura se informa en el servicio", async () => {
    const user = userEvent.setup()
    mockApi({
      "GET /orders/o-1": makeOrder({ status: "PICKED", ready_for_dispatch: true }),
      "GET /orders/o-1/history": { items: [] },
      "GET /orders/o-1/dispatch-readiness": { ready: true, checks: [] },
      "GET /carriers": page([makeCarrier()]),
      "POST /orders/o-1/shipments": () => apiError(409, "destination_not_covered"),
    })
    renderRoute("/pedidos/o-1")
    await user.click(await screen.findByRole("button", { name: "Crear envío" }))
    const form = within(await screen.findByRole("form", { name: "Envío" }))
    await screen.findByRole("option", { name: "Transportes del Sur S.A." })
    await user.selectOptions(form.getByLabelText(/Transportista/), "ca-1")
    await user.selectOptions(form.getByLabelText(/Servicio/), "cs-1")
    await user.type(form.getByLabelText(/Destinatario/), "Kiosco")
    await user.type(form.getByLabelText(/Dirección/), "Calle 1")
    await user.click(form.getByRole("button", { name: "Crear envío" }))
    expect(await form.findByText(/fuera de la cobertura/)).toBeInTheDocument()
  })
})
