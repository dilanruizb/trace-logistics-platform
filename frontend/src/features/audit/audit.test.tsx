import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { diffRows, formatAuditValue } from "@/lib/audit-diff"
import { timelinePath, trajectoryPath, traceTarget } from "@/lib/audit-labels"
import { apiError, mockApi, page } from "@/test/fetch-mock"
import { authResponse, jsonResponse, renderRoute, testUser } from "@/test/render"
import type { AuditEvent, TraceEvent } from "@/types/audit"

const AUDIT_ID = "a0000000-0000-4000-8000-000000000001"
const ENTITY_ID = "e0000000-0000-4000-8000-000000000001"

function makeAuditEvent(overrides: Partial<AuditEvent> = {}): AuditEvent {
  return {
    audit_id: AUDIT_ID,
    occurred_at: "2026-03-10T14:30:00Z",
    entity_type: "orders",
    entity_id: ENTITY_ID,
    operation: "UPDATE",
    event_type: "orders.status_changed",
    customer_id: null,
    actor_user_id: null,
    actor_type: "SYSTEM",
    source: "API",
    request_id: null,
    ip_address: null,
    status_from: "DRAFT",
    status_to: "CONFIRMED",
    changes: { status: { old: "DRAFT", new: "CONFIRMED" } },
    redacted_columns: null,
    prev_hash: "prevhash123",
    row_hash: "rowhash456",
    ...overrides,
  }
}

function makeTraceEvent(overrides: Partial<TraceEvent> = {}): TraceEvent {
  return {
    id: "t-1",
    occurred_at: "2026-03-10T14:30:00Z",
    kind: "ORDER",
    title: "Pedido creado",
    description: null,
    ref: null,
    quantity: null,
    warehouse_code: null,
    ...overrides,
  }
}

describe("utilidades de auditoría", () => {
  it("arma el diff antes/después según la operación", () => {
    expect(diffRows({ status: { old: "A", new: "B" } }, "UPDATE")).toEqual([
      { column: "status", before: "A", after: "B", hasBefore: true },
    ])
    expect(diffRows({ status: "A" }, "INSERT")).toEqual([
      { column: "status", before: undefined, after: "A", hasBefore: false },
    ])
    expect(diffRows(null, "UPDATE")).toEqual([])
    expect(formatAuditValue(null)).toBe("—")
    expect(formatAuditValue("")).toBe("(vacío)")
  })

  it("resuelve rutas de trazabilidad", () => {
    expect(timelinePath("shipment", "x")).toBe("/trazabilidad/envio/x")
    expect(trajectoryPath("serial", "x")).toBe("/trazabilidad/series/x")
    expect(traceTarget({ type: "LOT", id: "l1" } as never, false)).toBe("/trazabilidad/lotes/l1")
  })
})

describe("Auditoría", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("lista eventos con filtros, abre el detalle con el diff y verifica la integridad", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /customers": page([]),
      "GET /users": page([]),
      "GET /audit/entity-types": [{ entity_type: "orders", label: "Pedidos" }],
      "GET /audit/events": page([makeAuditEvent()]),
      [`GET /audit/events/${AUDIT_ID}`]: makeAuditEvent(),
      "GET /audit/integrity": { checked: 3, ok: true, first_broken: null },
    })
    renderRoute("/auditoria")

    expect(await screen.findByText("orders.status_changed")).toBeInTheDocument()
    await user.type(screen.getByLabelText("Filtrar por solicitud"), "req-1")
    await waitFor(() =>
      expect(
        api.calls("GET /audit/events").some((r) => r.search.includes("request_id=req-1"))
      ).toBe(true)
    )

    await user.click(
      screen.getByRole("button", { name: /Ver detalle del evento orders\.status_changed/ })
    )
    const sheet = within(await screen.findByRole("dialog"))
    expect(await sheet.findByText("rowhash456")).toBeInTheDocument()
    expect(sheet.getByText("prevhash123")).toBeInTheDocument()
    expect(sheet.getAllByText("CONFIRMED").length).toBeGreaterThan(0)

    await user.click(sheet.getByRole("button", { name: "Verificar integridad de la entidad" }))
    await waitFor(() => expect(api.calls("GET /audit/integrity")).toHaveLength(1))
    expect(api.calls("GET /audit/integrity")[0].search).toContain(`entity_id=${ENTITY_ID}`)
    expect(api.calls("GET /audit/integrity")[0].search).toContain("entity_type=orders")
  })

  it("muestra el resultado de una cadena alterada", async () => {
    const user = userEvent.setup()
    mockApi({
      "GET /customers": page([]),
      "GET /users": page([]),
      "GET /audit/entity-types": [],
      "GET /audit/events": page([makeAuditEvent()]),
      [`GET /audit/events/${AUDIT_ID}`]: makeAuditEvent(),
      "GET /audit/integrity": {
        checked: 3,
        ok: false,
        first_broken: { audit_id: AUDIT_ID, reason: "row_hash_mismatch" },
      },
    })
    renderRoute("/auditoria")
    await user.click(
      await screen.findByRole("button", { name: /Ver detalle del evento orders\.status_changed/ })
    )
    const sheet = within(await screen.findByRole("dialog"))
    await user.click(
      await sheet.findByRole("button", { name: "Verificar integridad de la entidad" })
    )
    expect(await sheet.findByText(/row_hash_mismatch|alter/i)).toBeInTheDocument()
  })

  it("no permite verificar sin audit.verify", async () => {
    const user = userEvent.setup()
    mockApi({
      "GET /customers": page([]),
      "GET /audit/entity-types": [],
      "GET /audit/events": page([makeAuditEvent()]),
      [`GET /audit/events/${AUDIT_ID}`]: makeAuditEvent(),
    })
    renderRoute("/auditoria", {
      session: authResponse({
        permissions: testUser.permissions.filter((c) => c !== "audit.verify" && c !== "users.read"),
      }),
    })
    await user.click(
      await screen.findByRole("button", { name: /Ver detalle del evento orders\.status_changed/ })
    )
    const sheet = within(await screen.findByRole("dialog"))
    await sheet.findByText("rowhash456")
    expect(
      sheet.queryByRole("button", { name: "Verificar integridad de la entidad" })
    ).not.toBeInTheDocument()
  })
})

describe("Trazabilidad", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("busca y muestra accesos directos", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /customers": page([]),
      "GET /traceability/search": [
        { type: "PRODUCT", id: "p-1", label: "Producto de prueba", number: "SKU-001" },
      ],
    })
    renderRoute("/trazabilidad")
    await user.type(await screen.findByRole("searchbox"), "SKU-001")
    await waitFor(() =>
      expect(api.calls("GET /traceability/search")[0].search).toContain("q=SKU-001")
    )
    const link = await screen.findByRole("link", { name: /SKU-001|Producto de prueba/ })
    expect(link).toHaveAttribute("href", "/trazabilidad/productos/p-1")
  })

  it("muestra la línea de tiempo cronológica con enlaces a las referencias", async () => {
    mockApi({
      "GET /customers": page([]),
      "GET /traceability/timeline/order/o-1": [
        makeTraceEvent(),
        makeTraceEvent({
          id: "t-2",
          kind: "SHIPMENT",
          title: "Envío creado",
          ref: { type: "SHIPMENT", id: "s-1", number: "ENV-0001" },
          actor: { id: "u-1", full_name: "Ana Admin" },
        }),
      ],
    })
    renderRoute("/trazabilidad/pedido/o-1")
    const list = await screen.findByRole("list", { name: /Línea de tiempo del pedido/ })
    const items = within(list).getAllByRole("listitem")
    expect(items).toHaveLength(2)
    expect(within(items[0]).getByText("Pedido creado")).toBeInTheDocument()
    expect(within(items[1]).getByRole("link", { name: /ENV-0001/ })).toHaveAttribute(
      "href",
      "/envios/s-1"
    )
  })

  it("muestra el error de la API en la trayectoria", async () => {
    mockApi({
      "GET /customers": page([]),
      "GET /traceability/products/p-9": () => apiError(404, "not_found", "Producto no encontrado."),
    })
    renderRoute("/trazabilidad/productos/p-9")
    expect(await screen.findByText(/Producto no encontrado/)).toBeInTheDocument()
  })

  it("muestra la trayectoria con resumen y eventos", async () => {
    const api = mockApi({
      "GET /customers": page([]),
      "GET /traceability/lots/l-1": () =>
        jsonResponse({
          ...page([makeTraceEvent({ title: "Recepción confirmada", kind: "RECEIPT" })]),
          summary: {
            label: "L-2026-01",
            status: "ACTIVE",
            owner: { id: "c1", name: "Cliente SA" },
          },
        }),
    })
    renderRoute("/trazabilidad/lotes/l-1?tipo=RECEIPT&desde=2026-01-01")
    expect(await screen.findByText("Recepción confirmada")).toBeInTheDocument()
    expect(screen.getAllByText(/Cliente SA/).length).toBeGreaterThan(0)
    expect(api.calls("GET /traceability/lots/l-1")[0].search).toContain("kind=RECEIPT")
    expect(api.calls("GET /traceability/lots/l-1")[0].search).toContain("date_from=2026-01-01")
  })
})
