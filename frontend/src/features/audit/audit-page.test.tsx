import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { apiError, mockApi, page } from "@/test/fetch-mock"
import { authResponse, renderRoute, testUser } from "@/test/render"
import type { AuditEvent } from "@/types/audit"

const AUDIT_ID = "a0000000-0000-4000-8000-000000000001"
const ENTITY_ID = "e0000000-0000-4000-8000-000000000001"

function makeEvent(overrides: Partial<AuditEvent> = {}): AuditEvent {
  return {
    audit_id: AUDIT_ID,
    occurred_at: "2026-03-10T14:30:00Z",
    entity_type: "orders",
    entity_id: ENTITY_ID,
    operation: "UPDATE",
    event_type: "orders.status_changed",
    customer_id: "c-1",
    customer_name: "Cliente SA",
    actor_user_id: "u-1",
    actor: { id: "u-1", full_name: "Ana Admin" },
    actor_type: "USER",
    source: "API",
    request_id: "req-123",
    ip_address: "10.0.0.5",
    status_from: "DRAFT",
    status_to: "CONFIRMED",
    changes: { status: { old: "DRAFT", new: "CONFIRMED" } },
    redacted_columns: [],
    prev_hash: "prevhash123",
    row_hash: "rowhash456",
    ...overrides,
  }
}

const ENTITY_TYPES = [
  { entity_type: "orders", label: "Pedidos" },
  { entity_type: "users", label: "Usuarios" },
  { entity_type: "role_permissions", label: "Permisos de rol" },
]

const EXTERNAL = {
  user_type: "external" as const,
  customer: { id: "c-1", business_name: "Cliente SA" },
  roles: [{ id: 9, name: "CUSTOMER_USER", customer_id: "c-1" }],
  permissions: ["traceability.read", "orders.read", "shipments.read"],
}

function auditApi(extra: Parameters<typeof mockApi>[0] = {}) {
  return mockApi({
    "GET /customers": page([]),
    "GET /users": page([{ id: "u-1", full_name: "Ana Admin" }]),
    "GET /audit/entity-types": { items: ENTITY_TYPES },
    "GET /audit/events": page([makeEvent()]),
    [`GET /audit/events/${AUDIT_ID}`]: makeEvent(),
    "GET /audit/integrity": { checked: 7, ok: true, first_broken: null },
    ...extra,
  })
}

const lastEventsQuery = (api: ReturnType<typeof mockApi>) =>
  new URLSearchParams(api.calls("GET /audit/events").at(-1)?.search ?? "")

describe("Auditoría: listado y filtros", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("traduce los filtros de la URL a los parámetros de la API", async () => {
    const api = auditApi()
    renderRoute(
      "/auditoria?q=abc&entidad=orders&id=" +
        ENTITY_ID +
        "&actor=u-1&cliente=c-1&tipo=orders.updated&operacion=UPDATE&origen=CLI" +
        "&desde=2026-03-01&hasta=2026-03-31&solicitud=req-9&pagina=2"
    )
    await screen.findByText("orders.status_changed")
    const query = lastEventsQuery(api)
    expect(Object.fromEntries(query)).toEqual({
      page: "2",
      page_size: "25",
      q: "abc",
      entity_type: "orders",
      entity_id: ENTITY_ID,
      actor_id: "u-1",
      customer_id: "c-1",
      event_type: "orders.updated",
      operation: "UPDATE",
      source: "CLI",
      date_from: "2026-03-01",
      date_to: "2026-03-31",
      request_id: "req-9",
    })
  })

  it("descarta valores inválidos de operación y origen en la URL", async () => {
    const api = auditApi()
    renderRoute("/auditoria?operacion=DELETE&origen=MAGIA")
    await screen.findByText("orders.status_changed")
    const query = lastEventsQuery(api)
    expect(query.has("operation")).toBe(false)
    expect(query.has("source")).toBe(false)
  })

  it("filtra desde los selectores y vuelve a la primera página", async () => {
    const user = userEvent.setup()
    const api = auditApi()
    renderRoute("/auditoria?pagina=3")
    await screen.findByText("orders.status_changed")
    await user.selectOptions(screen.getByLabelText("Filtrar por entidad"), "Pedidos")
    await user.selectOptions(screen.getByLabelText("Filtrar por operación"), "Modificación")
    await waitFor(() => {
      const query = lastEventsQuery(api)
      expect(query.get("entity_type")).toBe("orders")
      expect(query.get("operation")).toBe("UPDATE")
      expect(query.get("page")).toBe("1") // vuelve a la primera página
    })
  })

  it("muestra actor, origen, cambio de estado y entidad de cada fila", async () => {
    auditApi({
      "GET /audit/events": page([
        makeEvent(),
        makeEvent({
          audit_id: "a2",
          event_type: "users.created",
          entity_type: "users",
          operation: "INSERT",
          actor_user_id: null,
          actor: null,
          actor_type: "SYSTEM",
          source: "CLI",
          status_from: null,
          status_to: null,
        }),
      ]),
    })
    renderRoute("/auditoria")
    await screen.findByText("users.created")
    const table = within(screen.getByRole("table", { name: "Eventos de auditoría" }))
    const rows = table.getAllByRole("row")
    expect(within(rows[1]).getByText("Ana Admin")).toBeInTheDocument()
    expect(within(rows[1]).getByText("DRAFT → CONFIRMED")).toBeInTheDocument()
    expect(within(rows[1]).getByText("Pedidos")).toBeInTheDocument()
    expect(within(rows[1]).getByText("Modificación")).toBeInTheDocument()
    expect(within(rows[2]).getByText("Sistema")).toBeInTheDocument()
    expect(within(rows[2]).getByText("Línea de comandos")).toBeInTheDocument()
    expect(within(rows[2]).getByText("Alta")).toBeInTheDocument()
  })

  it("un evento con origen UNKNOWN (registro sin contexto) no queda en blanco", async () => {
    auditApi({ "GET /audit/events": page([makeEvent({ source: "UNKNOWN" as never })]) })
    renderRoute("/auditoria")
    await screen.findByText("orders.status_changed")
    const row = within(screen.getAllByRole("row")[1])
    expect(
      row.getAllByRole("cell").some((cell) => /unknown|desconocid/i.test(cell.textContent ?? ""))
    ).toBe(true)
  })

  // DEFECTO (frontend, menor): el filtro «origen» no ofrece UNKNOWN aunque la API lo acepta y las
  // filas escritas sin contexto (seeds anteriores, scripts) lo tienen. Ver AUDIT_SOURCES.
  it("el filtro de origen permite elegir los eventos de origen UNKNOWN", async () => {
    auditApi()
    renderRoute("/auditoria")
    await screen.findByText("orders.status_changed")
    const select = screen.getByLabelText("Filtrar por origen")
    const labels = within(select)
      .getAllByRole("option")
      .map((option) => option.textContent)
    expect(labels.some((label) => /desconocid|unknown/i.test(label ?? ""))).toBe(true)
  })

  it("pagina y cambia de página con los controles", async () => {
    const user = userEvent.setup()
    const api = auditApi({
      "GET /audit/events": {
        items: [makeEvent()],
        page: 1,
        page_size: 25,
        total: 60,
        pages: 3,
      },
    })
    renderRoute("/auditoria")
    expect(await screen.findByText("60 eventos")).toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: /siguiente/i }))
    await waitFor(() => expect(lastEventsQuery(api).get("page")).toBe("2"))
  })

  it("distingue «sin eventos» de «sin coincidencias» y limpia los filtros", async () => {
    const user = userEvent.setup()
    auditApi({ "GET /audit/events": page([]) })
    const { unmount } = renderRoute("/auditoria")
    expect(await screen.findByText("Todavía no hay eventos de auditoría.")).toBeInTheDocument()
    unmount()

    const api = auditApi({ "GET /audit/events": page([]) })
    const { router } = renderRoute("/auditoria?entidad=orders&operacion=INSERT")
    expect(
      await screen.findByText("No hay eventos que coincidan con los filtros.")
    ).toBeInTheDocument()
    await user.click(screen.getAllByRole("button", { name: "Limpiar filtros" })[0])
    await waitFor(() => expect(router.state.location.search).toBe(""))
    await waitFor(() => expect(lastEventsQuery(api).has("entity_type")).toBe(false))
  })

  it("muestra el error de la API con reintento", async () => {
    const user = userEvent.setup()
    let attempt = 0
    const api = auditApi({
      "GET /audit/events": () => {
        attempt += 1
        return attempt === 1
          ? apiError(500, "internal_error", "Falla de prueba")
          : new Response(JSON.stringify(page([makeEvent()])), {
              headers: { "Content-Type": "application/json" },
            })
      },
    })
    renderRoute("/auditoria")
    expect(
      await screen.findByText("No se pudieron cargar los eventos de auditoría.")
    ).toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: /reintentar/i }))
    expect(await screen.findByText("orders.status_changed")).toBeInTheDocument()
    expect(api.calls("GET /audit/events")).toHaveLength(2)
  })

  it("el filtro de actor es una lista con users.read y un campo de ID sin ese permiso", async () => {
    auditApi()
    const first = renderRoute("/auditoria")
    expect(await screen.findByLabelText("Filtrar por actor")).toBeInTheDocument()
    expect(screen.queryByLabelText("Filtrar por identificador de actor")).not.toBeInTheDocument()
    first.unmount()

    auditApi()
    renderRoute("/auditoria", {
      session: authResponse({
        permissions: testUser.permissions.filter((c) => c !== "users.read"),
      }),
    })
    expect(await screen.findByLabelText("Filtrar por identificador de actor")).toBeInTheDocument()
    expect(screen.queryByLabelText("Filtrar por actor")).not.toBeInTheDocument()
  })
})

describe("Auditoría: verificación de integridad", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("verifica los registros recientes sin entidad y muestra el resultado", async () => {
    const user = userEvent.setup()
    const api = auditApi()
    renderRoute("/auditoria")
    await user.click(await screen.findByRole("button", { name: "Verificar integridad reciente" }))
    expect(await screen.findByText("Integridad verificada")).toBeInTheDocument()
    expect(screen.getByText(/7 registros/)).toBeInTheDocument()
    expect(api.calls("GET /audit/integrity")[0].search).toBe("")
  })

  it("con entidad e ID filtrados verifica esa cadena", async () => {
    const user = userEvent.setup()
    const api = auditApi()
    renderRoute(`/auditoria?entidad=orders&id=${ENTITY_ID}`)
    await user.click(
      await screen.findByRole("button", { name: "Verificar integridad de la entidad" })
    )
    await waitFor(() => expect(api.calls("GET /audit/integrity")).toHaveLength(1))
    const query = new URLSearchParams(api.calls("GET /audit/integrity")[0].search)
    expect(query.get("entity_type")).toBe("orders")
    expect(query.get("entity_id")).toBe(ENTITY_ID)
  })

  it("avisa de una cadena alterada con el primer registro afectado", async () => {
    const user = userEvent.setup()
    auditApi({
      "GET /audit/integrity": {
        checked: 4,
        ok: false,
        first_broken: { audit_id: AUDIT_ID, reason: "prev_hash_mismatch" },
      },
    })
    renderRoute("/auditoria")
    await user.click(await screen.findByRole("button", { name: "Verificar integridad reciente" }))
    const alert = await screen.findByRole("alert")
    expect(alert).toHaveTextContent("Se detectó una inconsistencia")
    expect(alert).toHaveTextContent(AUDIT_ID)
    expect(alert).toHaveTextContent("prev_hash_mismatch")
  })

  it("informa un error de la API al verificar (por ejemplo, sin permiso)", async () => {
    const user = userEvent.setup()
    auditApi({ "GET /audit/integrity": () => apiError(403, "forbidden", "Sin permiso") })
    renderRoute("/auditoria")
    await user.click(await screen.findByRole("button", { name: "Verificar integridad reciente" }))
    expect(await screen.findByText(/No se pudo verificar la integridad/)).toBeInTheDocument()
  })

  it("sin audit.verify no hay botón de verificación", async () => {
    auditApi()
    renderRoute("/auditoria", {
      session: authResponse({
        permissions: testUser.permissions.filter((c) => c !== "audit.verify"),
      }),
    })
    await screen.findByText("orders.status_changed")
    expect(screen.queryByRole("button", { name: /Verificar integridad/ })).not.toBeInTheDocument()
  })
})

describe("Auditoría: detalle del evento", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  async function openDetail(event: AuditEvent) {
    const user = userEvent.setup()
    auditApi({
      "GET /audit/events": page([event]),
      [`GET /audit/events/${event.audit_id}`]: event,
    })
    renderRoute("/auditoria")
    await user.click(await screen.findByRole("button", { name: /Ver detalle del evento/ }))
    return within(await screen.findByRole("dialog"))
  }

  it("muestra el diff antes/después de una modificación y los datos de atribución", async () => {
    const sheet = await openDetail(makeEvent())
    const diff = within(await sheet.findByRole("table", { name: "Cambios del evento" }))
    const row = within(diff.getAllByRole("row")[1])
    expect(row.getByText("status")).toBeInTheDocument()
    expect(row.getByText("DRAFT")).toBeInTheDocument()
    expect(row.getByText("CONFIRMED")).toBeInTheDocument()
    expect(sheet.getByText("req-123")).toBeInTheDocument()
    expect(sheet.getByText("10.0.0.5")).toBeInTheDocument()
    expect(sheet.getByText("Cliente SA")).toBeInTheDocument()
    expect(sheet.getByText("Ana Admin")).toBeInTheDocument()
  })

  it("en un alta solo hay valores «después» y el primer registro lo indica", async () => {
    const sheet = await openDetail(
      makeEvent({
        operation: "INSERT",
        event_type: "orders.created",
        status_from: null,
        status_to: "DRAFT",
        prev_hash: null,
        changes: { status: "DRAFT", customer_id: "c-1" },
      })
    )
    const diff = within(await sheet.findByRole("table", { name: "Cambios del evento" }))
    const rows = diff.getAllByRole("row").slice(1)
    expect(rows).toHaveLength(2)
    for (const row of rows) expect(within(row).getAllByRole("cell")[1]).toHaveTextContent("—")
    expect(sheet.getByText("Primer registro de la entidad")).toBeInTheDocument()
  })

  it("nunca muestra datos sensibles: lista solo el nombre de las columnas redactadas", async () => {
    const sheet = await openDetail(
      makeEvent({
        entity_type: "users",
        event_type: "users.updated",
        changes: {},
        redacted_columns: ["password_hash"],
      })
    )
    expect(await sheet.findByText("Este evento no registra cambios de datos.")).toBeInTheDocument()
    expect(sheet.getByText("Columnas sensibles no registradas:")).toBeInTheDocument()
    expect(sheet.getByText("password_hash")).toBeInTheDocument()
  })

  it("enlaza al historial de la entidad y al registro cuando hay pantalla", async () => {
    const sheet = await openDetail(makeEvent())
    expect(sheet.getByRole("link", { name: "Historial de la entidad" })).toHaveAttribute(
      "href",
      `/auditoria?entidad=orders&id=${ENTITY_ID}`
    )
    expect(sheet.getByRole("link", { name: "Ver registro" })).toHaveAttribute(
      "href",
      `/pedidos/${ENTITY_ID}`
    )
  })

  it("sin pantalla de detalle para la entidad no ofrece «Ver registro»", async () => {
    const sheet = await openDetail(
      makeEvent({ entity_type: "role_permissions", event_type: "role_permissions.created" })
    )
    expect(await sheet.findByRole("link", { name: "Historial de la entidad" })).toBeInTheDocument()
    expect(sheet.queryByRole("link", { name: "Ver registro" })).not.toBeInTheDocument()
  })

  it("muestra el error si el detalle no existe", async () => {
    const user = userEvent.setup()
    auditApi({
      [`GET /audit/events/${AUDIT_ID}`]: () => apiError(404, "not_found", "No existe"),
    })
    renderRoute("/auditoria")
    await user.click(await screen.findByRole("button", { name: /Ver detalle del evento/ }))
    expect(await screen.findByText("No se pudo cargar el evento.")).toBeInTheDocument()
  })

  it("el detalle se abre y cierra con el parámetro de la URL", async () => {
    const user = userEvent.setup()
    auditApi()
    const { router } = renderRoute(`/auditoria?evento=${AUDIT_ID}`)
    const dialog = await screen.findByRole("dialog")
    expect(await within(dialog).findByText("rowhash456")).toBeInTheDocument()
    await user.keyboard("{Escape}")
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument())
    expect(router.state.location.search).not.toContain("evento")
  })
})

describe("Auditoría: acceso por rol", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("un usuario de cliente no accede a /auditoria ni la ve en el menú, pero sí a Trazabilidad", async () => {
    const api = auditApi()
    renderRoute("/auditoria", { session: authResponse(EXTERNAL) })
    expect(await screen.findByRole("heading", { name: "Sin permisos" })).toBeInTheDocument()
    expect(api.calls("GET /audit/events")).toHaveLength(0)
    const nav = within(screen.getByRole("navigation", { name: "Navegación principal" }))
    expect(nav.queryByRole("link", { name: /Auditoría/ })).not.toBeInTheDocument()
    expect(nav.getByRole("link", { name: /Trazabilidad/ })).toHaveAttribute("href", "/trazabilidad")
  })

  it("un cliente con audit.read heredado de un rol erróneo sigue sin acceso (solo internos)", async () => {
    const api = auditApi()
    renderRoute("/auditoria", {
      session: authResponse({ ...EXTERNAL, permissions: [...EXTERNAL.permissions, "audit.read"] }),
    })
    expect(await screen.findByRole("heading", { name: "Sin permisos" })).toBeInTheDocument()
    expect(api.calls("GET /audit/events")).toHaveLength(0)
  })

  it("un interno sin audit.read (operario) recibe «Sin permisos»", async () => {
    const api = auditApi()
    renderRoute("/auditoria", {
      session: authResponse({
        roles: [{ id: 5, name: "WAREHOUSE_OPERATOR", customer_id: null }],
        permissions: ["inventory.read", "traceability.read"],
      }),
    })
    expect(await screen.findByRole("heading", { name: "Sin permisos" })).toBeInTheDocument()
    expect(api.calls("GET /audit/events")).toHaveLength(0)
  })

  it("el auditor ve Auditoría y Trazabilidad en el menú, sin etiqueta «Pronto»", async () => {
    auditApi()
    renderRoute("/auditoria", {
      session: authResponse({
        roles: [{ id: 8, name: "AUDITOR", customer_id: null }],
        permissions: ["audit.read", "audit.verify", "traceability.read", "users.read"],
      }),
    })
    await screen.findByText("orders.status_changed")
    const nav = within(screen.getByRole("navigation", { name: "Navegación principal" }))
    expect(nav.getByRole("link", { name: /Auditoría/ })).toHaveAttribute("href", "/auditoria")
    expect(nav.getByRole("link", { name: /Trazabilidad/ })).toHaveAttribute("href", "/trazabilidad")
    expect(nav.queryByText("Pronto")).not.toBeInTheDocument()
  })
})
