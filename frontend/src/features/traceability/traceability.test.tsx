import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { makeLot, makeProduct, makeSerial } from "@/test/catalog-fixtures"
import { apiError, mockApi, page } from "@/test/fetch-mock"
import { makeReceipt } from "@/test/inventory-fixtures"
import { makeOrder, makeReadiness } from "@/test/order-fixtures"
import { authResponse, renderRoute, testUser } from "@/test/render"
import { makeShipment } from "@/test/shipment-fixtures"
import type { TraceEvent, Trajectory } from "@/types/audit"

const EXTERNAL = {
  user_type: "external" as const,
  customer: { id: "c-1", business_name: "Cliente SA" },
  roles: [{ id: 9, name: "CUSTOMER_USER", customer_id: "c-1" }],
  permissions: [
    "traceability.read",
    "orders.read",
    "shipments.read",
    "receipts.read",
    "products.read",
  ],
}

function makeEvent(overrides: Partial<TraceEvent> = {}): TraceEvent {
  return {
    id: "t-1",
    occurred_at: "2026-03-10T14:30:00Z",
    kind: "ORDER",
    title: "Pedido creado",
    description: null,
    ref: null,
    quantity: null,
    warehouse_code: null,
    actor: null,
    data: {},
    ...overrides,
  }
}

/** Respuesta paginada de la línea de tiempo tal como la devuelve el backend. */
const timelinePage = (items: TraceEvent[], extra: object = {}) => ({
  items,
  page: 1,
  page_size: 200,
  total: items.length,
  pages: items.length ? 1 : 0,
  ...extra,
})

function trajectory(items: TraceEvent[], summary: Trajectory["summary"], extra: object = {}) {
  return { ...timelinePage(items, { page_size: 25 }), summary, ...extra }
}

const SUMMARY: NonNullable<Trajectory["summary"]> = {
  label: "Producto de prueba",
  sku: "SKU-001",
  status: "ACTIVE",
  owner: { id: "c-1", name: "Cliente SA" },
  stock_by_location: [
    { warehouse_code: "DEP1", location_code: "DEP1/A/01/P01", quantity: "15.000" },
  ],
}

const lastQuery = (api: ReturnType<typeof mockApi>, key: string) =>
  new URLSearchParams(api.calls(key).at(-1)?.search ?? "")

describe("Trazabilidad: búsqueda", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("no consulta con menos de 2 caracteres y lo explica", async () => {
    const user = userEvent.setup()
    const api = mockApi({ "GET /customers": page([]), "GET /traceability/search": { items: [] } })
    renderRoute("/trazabilidad")
    expect(
      await screen.findByText("Ingresá al menos 2 caracteres para buscar.")
    ).toBeInTheDocument()
    await user.type(screen.getByRole("searchbox"), "a")
    await new Promise((resolve) => setTimeout(resolve, 450)) // debounce de la búsqueda
    expect(api.calls("GET /traceability/search")).toHaveLength(0)
    expect(screen.getByText("Ingresá al menos 2 caracteres para buscar.")).toBeInTheDocument()
  })

  it("busca con la consulta de la URL (recortada) y muestra los accesos por tipo", async () => {
    const api = mockApi({
      "GET /customers": page([]),
      "GET /traceability/search": {
        items: [
          {
            type: "PRODUCT",
            id: "p-1",
            label: "Producto",
            number: "SKU-001",
            description: "Marca",
          },
          {
            type: "LOT",
            id: "l-1",
            label: "Lote L-1",
            number: "L-1",
            description: "SKU-001 · Producto",
          },
          { type: "SERIAL", id: "s-1", label: "Serie SN-1", number: "SN-1", description: null },
          {
            type: "ORDER",
            id: "o-1",
            label: "Pedido PED-000001",
            number: "PED-000001",
            description: "Reservado",
          },
          {
            type: "RECEIPT",
            id: "r-1",
            label: "Recepción RCP-000001",
            number: "RCP-000001",
            description: null,
          },
          {
            type: "SHIPMENT",
            id: "sh-1",
            label: "Envío ENV-000001",
            number: "ENV-000001",
            description: null,
          },
          {
            type: "INCIDENT",
            id: "i-1",
            label: "Incidencia INC-000001",
            number: "INC-000001",
            description: null,
          },
          {
            type: "RECEIPT_ORDER",
            id: "ro-1",
            label: "Orden de recepción REC-000001",
            number: "REC-000001",
            description: null,
          },
        ],
      },
    })
    renderRoute("/trazabilidad?q=%20SKU%20")
    const results = within(await screen.findByRole("list", { name: "Resultados" }))
    expect(lastQuery(api, "GET /traceability/search").get("q")).toBe("SKU")
    const href = (name: RegExp) => results.getByRole("link", { name }).getAttribute("href")
    expect(href(/^Producto$/)).toBe("/trazabilidad/productos/p-1")
    expect(href(/Lote L-1/)).toBe("/trazabilidad/lotes/l-1")
    expect(href(/Serie SN-1/)).toBe("/trazabilidad/series/s-1")
    expect(href(/PED-000001/)).toBe("/trazabilidad/pedido/o-1")
    expect(href(/RCP-000001/)).toBe("/trazabilidad/recepcion/r-1")
    expect(href(/ENV-000001/)).toBe("/trazabilidad/envio/sh-1")
    expect(href(/INC-000001/)).toBe("/incidencias/i-1")
    expect(href(/REC-000001/)).toBe("/ordenes-recepcion/ro-1")
    expect(results.getByText("Reservado")).toBeInTheDocument()
  })

  it("informa cuando no hay resultados y cuando la API falla", async () => {
    mockApi({ "GET /customers": page([]), "GET /traceability/search": { items: [] } })
    const first = renderRoute("/trazabilidad?q=nada")
    expect(await screen.findByText("No se encontró nada para «nada».")).toBeInTheDocument()
    first.unmount()

    mockApi({
      "GET /customers": page([]),
      "GET /traceability/search": () => apiError(422, "validation_error", "Consulta inválida"),
    })
    renderRoute("/trazabilidad?q=xx")
    expect(await screen.findByText("No se pudo realizar la búsqueda.")).toBeInTheDocument()
  })

  it("para un cliente, los resultados internos (preparación, despacho) no son enlaces", async () => {
    mockApi({
      "GET /traceability/search": {
        items: [
          {
            type: "PICKING_ORDER",
            id: "pk-1",
            label: "Preparación PICK-1",
            number: "PICK-1",
            description: null,
          },
          {
            type: "ORDER",
            id: "o-1",
            label: "Pedido PED-000001",
            number: "PED-000001",
            description: null,
          },
        ],
      },
    })
    renderRoute("/trazabilidad?q=PI", { session: authResponse(EXTERNAL) })
    const results = within(await screen.findByRole("list", { name: "Resultados" }))
    expect(results.queryByRole("link", { name: /PICK-1/ })).not.toBeInTheDocument()
    expect(results.getByText("Preparación PICK-1")).toBeInTheDocument()
    expect(results.getByRole("link", { name: /PED-000001/ })).toHaveAttribute(
      "href",
      "/trazabilidad/pedido/o-1"
    )
  })

  it("sin traceability.read la sección muestra «Sin permisos»", async () => {
    const api = mockApi({ "GET /traceability/search": { items: [] } })
    renderRoute("/trazabilidad?q=ab", {
      session: authResponse({
        permissions: testUser.permissions.filter((c) => c !== "traceability.read"),
      }),
    })
    expect(await screen.findByRole("heading", { name: "Sin permisos" })).toBeInTheDocument()
    expect(api.calls("GET /traceability/search")).toHaveLength(0)
  })
})

describe("Trazabilidad: línea de tiempo", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  const EVENTS = [
    makeEvent({
      id: "t-1",
      kind: "REQUEST",
      title: "Solicitud SOL-000001 creada",
      actor: { id: "u-1", full_name: "Ana Admin" },
    }),
    makeEvent({
      id: "t-2",
      kind: "MOVEMENT",
      title: "Salida por despacho",
      description: "Disponible → —",
      quantity: "6.000",
      warehouse_code: "DEP1",
      ref: { type: "MOVEMENT", id: "m-1", number: "MOV-000010" },
    }),
    makeEvent({
      id: "t-3",
      kind: "PICKING",
      title: "Preparación completada",
      ref: { type: "PICKING_ORDER", id: "pk-1", number: "PICK-000001" },
    }),
    makeEvent({
      id: "t-4",
      kind: "DISPATCH",
      title: "Despacho DSP-000001 confirmado",
      ref: { type: "DISPATCH", id: "d-1", number: "DSP-000001" },
    }),
    makeEvent({
      id: "t-5",
      kind: "INCIDENT",
      title: "Incidencia INC-000001 registrada",
      ref: { type: "INCIDENT", id: "i-1", number: "INC-000001" },
    }),
  ]

  it("acepta la respuesta paginada de la API y mantiene el orden cronológico recibido", async () => {
    const api = mockApi({
      "GET /customers": page([]),
      "GET /traceability/timeline/order/o-1": timelinePage(EVENTS),
    })
    renderRoute("/trazabilidad/pedido/o-1")
    const list = await screen.findByRole("list", { name: "Línea de tiempo del pedido" })
    const items = within(list).getAllByRole("listitem")
    expect(items.map((item) => within(item).getAllByText(/./)[0].textContent)).toEqual(
      EVENTS.map((event) => event.title)
    )
    expect(api.calls("GET /traceability/timeline/order/o-1")).toHaveLength(1)
    // detalles del evento de movimiento
    expect(within(items[1]).getByText("Cantidad: 6")).toBeInTheDocument()
    expect(within(items[1]).getByText("Depósito DEP1")).toBeInTheDocument()
    expect(within(items[1]).getByRole("link", { name: "Movimiento MOV-000010" })).toHaveAttribute(
      "href",
      "/movimientos/m-1"
    )
    // un usuario interno ve el actor
    expect(within(items[0]).getByText("Ana Admin")).toBeInTheDocument()
    expect(screen.getByRole("link", { name: /Volver al detalle/ })).toHaveAttribute(
      "href",
      "/pedidos/o-1"
    )
  })

  it("resuelve los tres tipos de la URL con su endpoint y su etiqueta", async () => {
    const api = mockApi({
      "GET /customers": page([]),
      "GET /traceability/timeline/receipt/r-1": timelinePage([
        makeEvent({ kind: "RECEIPT", title: "Recepción registrada" }),
      ]),
      "GET /traceability/timeline/shipment/sh-1": timelinePage([
        makeEvent({ kind: "SHIPMENT", title: "Envío creado" }),
      ]),
    })
    const first = renderRoute("/trazabilidad/recepcion/r-1")
    expect(
      await screen.findByRole("list", { name: "Línea de tiempo del recepción" })
    ).toBeInTheDocument()
    expect(screen.getByRole("link", { name: /Volver al detalle/ })).toHaveAttribute(
      "href",
      "/recepciones/r-1"
    )
    first.unmount()
    renderRoute("/trazabilidad/envio/sh-1")
    expect(
      await screen.findByRole("list", { name: "Línea de tiempo del envío" })
    ).toBeInTheDocument()
    expect(screen.getByRole("link", { name: /Volver al detalle/ })).toHaveAttribute(
      "href",
      "/envios/sh-1"
    )
    expect(api.calls("GET /traceability/timeline/receipt/r-1")).toHaveLength(1)
  })

  it("con un tipo inválido no consulta la API y ofrece volver", async () => {
    const api = mockApi({ "GET /customers": page([]) })
    renderRoute("/trazabilidad/factura/x-1")
    expect(await screen.findByText("Tipo de trazabilidad no válido.")).toBeInTheDocument()
    expect(screen.getByRole("link", { name: "Ir a Trazabilidad" })).toHaveAttribute(
      "href",
      "/trazabilidad"
    )
    expect(api.requests.filter((r) => r.path.startsWith("/traceability"))).toHaveLength(0)
  })

  it("muestra el error 404 (fuera de alcance) y la lista vacía", async () => {
    mockApi({
      "GET /customers": page([]),
      "GET /traceability/timeline/order/o-404": () =>
        apiError(404, "not_found", "El pedido no existe."),
      "GET /traceability/timeline/order/o-0": timelinePage([]),
    })
    const first = renderRoute("/trazabilidad/pedido/o-404")
    expect(await screen.findByText("No se pudo cargar la línea de tiempo.")).toBeInTheDocument()
    expect(screen.getByText(/El pedido no existe/)).toBeInTheDocument()
    first.unmount()
    renderRoute("/trazabilidad/pedido/o-0")
    expect(await screen.findByText("Todavía no hay eventos registrados.")).toBeInTheDocument()
  })

  it("la vista del cliente no muestra actores ni enlaces a registros internos", async () => {
    mockApi({
      "GET /traceability/timeline/order/o-1": timelinePage(
        EVENTS.map((event) => ({ ...event, actor: null }))
      ),
    })
    renderRoute("/trazabilidad/pedido/o-1", { session: authResponse(EXTERNAL) })
    const list = await screen.findByRole("list", { name: "Línea de tiempo del pedido" })
    expect(within(list).queryByText("Ana Admin")).not.toBeInTheDocument()
    expect(within(list).queryByRole("link", { name: /PICK-000001/ })).not.toBeInTheDocument()
    expect(within(list).queryByRole("link", { name: /DSP-000001/ })).not.toBeInTheDocument()
    expect(within(list).getByText(/PICK-000001/)).toBeInTheDocument() // referencia como texto
    expect(within(list).getByRole("link", { name: /INC-000001/ })).toHaveAttribute(
      "href",
      "/incidencias/i-1"
    )
  })

  // DEFECTO (frontend): la API pagina la línea de tiempo (200 eventos por defecto, máx. 500) pero
  // getTimeline solo pide la primera página y descarta `total`/`pages`: un pedido con más eventos
  // se muestra truncado sin aviso. Ver services/traceability.ts (getTimeline).
  it("avisa cuando la línea de tiempo tiene más eventos que los mostrados", async () => {
    mockApi({
      "GET /customers": page([]),
      "GET /traceability/timeline/order/o-1": timelinePage(EVENTS, { total: 450, pages: 3 }),
    })
    renderRoute("/trazabilidad/pedido/o-1")
    await screen.findByRole("list", { name: "Línea de tiempo del pedido" })
    expect(
      screen.queryByText(/450/) ?? screen.queryByRole("button", { name: /siguiente|más/i })
    ).not.toBeNull()
  })
})

describe("Trazabilidad: trayectoria", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("muestra resumen, existencia por ubicación y eventos, y traduce la URL a filtros de la API", async () => {
    const api = mockApi({
      "GET /customers": page([]),
      "GET /traceability/products/p-1": trajectory(
        [
          makeEvent({
            kind: "RECEIPT",
            title: "Recibido en la recepción RCP-000001",
            quantity: "15.000",
          }),
        ],
        SUMMARY
      ),
    })
    renderRoute(
      "/trazabilidad/productos/p-1?tipo=RECEIPT&desde=2026-01-01&hasta=2026-01-31&pagina=2"
    )
    expect(await screen.findByText("Recibido en la recepción RCP-000001")).toBeInTheDocument()
    expect(Object.fromEntries(lastQuery(api, "GET /traceability/products/p-1"))).toEqual({
      page: "2",
      page_size: "25",
      kind: "RECEIPT",
      date_from: "2026-01-01",
      date_to: "2026-01-31",
    })
    expect(screen.getByText("Producto de prueba")).toBeInTheDocument()
    expect(screen.getByText("SKU-001")).toBeInTheDocument()
    expect(screen.getAllByText("Cliente SA").length).toBeGreaterThan(0)
    const stock = within(screen.getByRole("table", { name: "Existencia por ubicación" }))
    expect(stock.getByText("DEP1/A/01/P01")).toBeInTheDocument()
    expect(stock.getByText("15")).toBeInTheDocument()
  })

  it("cada tipo (producto, lote, serie) usa su endpoint y su ruta de regreso", async () => {
    mockApi({
      "GET /customers": page([]),
      "GET /traceability/products/p-1": trajectory([], SUMMARY),
      "GET /traceability/lots/l-1": trajectory([], { ...SUMMARY, label: "L-1" }),
      "GET /traceability/serials/s-1": trajectory([], { ...SUMMARY, label: "SN-1" }),
    })
    for (const [path, back, label] of [
      ["/trazabilidad/productos/p-1", "/productos/p-1", "Trayectoria: producto"],
      ["/trazabilidad/lotes/l-1", "/lotes", "Trayectoria: lote"],
      ["/trazabilidad/series/s-1", "/series", "Trayectoria: número de serie"],
    ] as const) {
      const view = renderRoute(path)
      expect(await screen.findByRole("heading", { name: label })).toBeInTheDocument()
      expect(screen.getByRole("link", { name: /Volver/ })).toHaveAttribute("href", back)
      view.unmount()
    }
  })

  it("el filtro de tipo de evento actualiza la URL y la consulta", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /customers": page([]),
      "GET /traceability/products/p-1": trajectory([makeEvent()], SUMMARY),
    })
    const { router } = renderRoute("/trazabilidad/productos/p-1")
    await screen.findByText("Pedido creado")
    await user.selectOptions(screen.getByLabelText("Filtrar por tipo de evento"), "Movimientos")
    await waitFor(() =>
      expect(lastQuery(api, "GET /traceability/products/p-1").get("kind")).toBe("MOVEMENT")
    )
    expect(router.state.location.search).toContain("tipo=MOVEMENT")
  })

  it("paginación y estado vacío con filtros", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /customers": page([]),
      "GET /traceability/products/p-1": trajectory([makeEvent()], SUMMARY, { total: 60, pages: 3 }),
      "GET /traceability/products/p-2": trajectory([], SUMMARY),
    })
    const first = renderRoute("/trazabilidad/productos/p-1")
    expect(await screen.findByText("60 eventos")).toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: /siguiente/i }))
    await waitFor(() =>
      expect(lastQuery(api, "GET /traceability/products/p-1").get("page")).toBe("2")
    )
    first.unmount()
    renderRoute("/trazabilidad/productos/p-2?tipo=DELIVERY")
    expect(
      await screen.findByText("No hay eventos que coincidan con los filtros.")
    ).toBeInTheDocument()
  })

  it("la vista del cliente no incluye existencia por ubicación ni actores", async () => {
    const customerSummary = { ...SUMMARY, stock_by_location: undefined }
    mockApi({
      "GET /traceability/lots/l-1": trajectory(
        [makeEvent({ kind: "RECEIPT", title: "Recibido" })],
        customerSummary
      ),
    })
    renderRoute("/trazabilidad/lotes/l-1", { session: authResponse(EXTERNAL) })
    expect(await screen.findByText("Recibido")).toBeInTheDocument()
    expect(
      screen.queryByRole("table", { name: "Existencia por ubicación" })
    ).not.toBeInTheDocument()
    expect(screen.queryByText("DEP1/A/01/P01")).not.toBeInTheDocument()
  })

  it("muestra los errores de la API (404 y filtros inválidos)", async () => {
    mockApi({
      "GET /customers": page([]),
      "GET /traceability/products/p-9": () => apiError(404, "not_found", "El producto no existe."),
      "GET /traceability/serials/s-9": () =>
        apiError(422, "invalid_filter", "No coincide con la serie consultada."),
    })
    const first = renderRoute("/trazabilidad/productos/p-9")
    expect(await screen.findByText(/El producto no existe/)).toBeInTheDocument()
    first.unmount()
    renderRoute("/trazabilidad/series/s-9")
    expect(await screen.findByText(/No coincide con la serie consultada/)).toBeInTheDocument()
  })
})

describe("Trazabilidad: accesos desde los detalles", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("el detalle de un pedido enlaza a su línea de tiempo solo con traceability.read", async () => {
    const routes = {
      "GET /orders/o-1": makeOrder({ id: "o-1" }),
      "GET /orders/o-1/history": { items: [] },
      "GET /orders/o-1/dispatch-readiness": makeReadiness(),
    }
    mockApi(routes)
    const first = renderRoute("/pedidos/o-1")
    expect(await screen.findByRole("link", { name: "Línea de tiempo" })).toHaveAttribute(
      "href",
      "/trazabilidad/pedido/o-1"
    )
    first.unmount()

    mockApi(routes)
    renderRoute("/pedidos/o-1", {
      session: authResponse({
        permissions: testUser.permissions.filter((c) => c !== "traceability.read"),
      }),
    })
    await screen.findByRole("heading", { name: /PED-/ })
    expect(screen.queryByRole("link", { name: "Línea de tiempo" })).not.toBeInTheDocument()
  })

  it("el detalle de un envío y de una recepción enlazan a su línea de tiempo", async () => {
    mockApi({
      "GET /shipments/sh-1": makeShipment({ id: "sh-1" }),
      "GET /shipments/sh-1/tracking": { items: [] },
    })
    const first = renderRoute("/envios/sh-1")
    expect(await screen.findByRole("link", { name: "Línea de tiempo" })).toHaveAttribute(
      "href",
      "/trazabilidad/envio/sh-1"
    )
    first.unmount()

    mockApi({ "GET /receipts/r-1": makeReceipt({ id: "r-1" }) })
    renderRoute("/recepciones/r-1")
    expect(await screen.findByRole("link", { name: "Línea de tiempo" })).toHaveAttribute(
      "href",
      "/trazabilidad/recepcion/r-1"
    )
  })

  it("el detalle de un producto enlaza a su trayectoria", async () => {
    mockApi({
      "GET /products/p-1": makeProduct({ id: "p-1" }),
      "GET /products/p-1/identifiers": [],
    })
    renderRoute("/productos/p-1")
    expect(await screen.findByRole("link", { name: "Trayectoria" })).toHaveAttribute(
      "href",
      "/trazabilidad/productos/p-1"
    )
  })

  it("las tablas de lotes y series tienen un acceso a la trayectoria de cada fila", async () => {
    mockApi({
      "GET /customers": page([]),
      "GET /products": page([makeProduct({ id: "p-1", tracking_type: "LOT" })]),
      "GET /lots": page([makeLot({ id: "l-1", lot_code: "LOT-A" })]),
      "GET /serials": page([makeSerial({ id: "s-1", serial_number: "SN-A" })]),
    })
    const first = renderRoute("/lotes")
    expect(await screen.findByRole("link", { name: "Trayectoria de LOT-A" })).toHaveAttribute(
      "href",
      "/trazabilidad/lotes/l-1"
    )
    first.unmount()
    renderRoute("/series")
    expect(await screen.findByRole("link", { name: "Trayectoria de SN-A" })).toHaveAttribute(
      "href",
      "/trazabilidad/series/s-1"
    )
  })
})
