import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { entityPath, eventLabel } from "@/lib/notification-labels"
import { apiError, mockApi, page } from "@/test/fetch-mock"
import { makeNotification, makePreferences } from "@/test/notification-fixtures"
import { authResponse, jsonResponse, renderRoute } from "@/test/render"
import { NOTIFICATION_EVENT_TYPES } from "@/types/notifications"

const UNREAD = (unread: number) => ({ "GET /notifications/unread-count": { unread } })

describe("Campana de notificaciones", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("muestra el contador de no leídas y lo expone en la etiqueta accesible", async () => {
    mockApi({ ...UNREAD(3), "GET /notifications": page([]) })
    renderRoute("/")
    const bell = await screen.findByRole("button", { name: "Notificaciones: 3 sin leer" })
    expect(within(bell).getByTestId("notification-unread-count")).toHaveTextContent("3")
  })

  it("sin no leídas no hay insignia", async () => {
    mockApi({ ...UNREAD(0), "GET /notifications": page([]) })
    renderRoute("/")
    const bell = await screen.findByRole("button", { name: "Notificaciones" })
    expect(within(bell).queryByTestId("notification-unread-count")).not.toBeInTheDocument()
  })

  it("con más de 99 muestra 99+", async () => {
    mockApi({ ...UNREAD(250), "GET /notifications": page([]) })
    renderRoute("/")
    expect(await screen.findByTestId("notification-unread-count")).toHaveTextContent("99+")
  })

  it("si el contador falla lo dice y no inventa un número", async () => {
    mockApi({ "GET /notifications/unread-count": () => apiError(500, "internal_error") })
    renderRoute("/")
    const bell = await screen.findByRole("button", {
      name: "Notificaciones (no se pudo actualizar el contador)",
    })
    expect(within(bell).queryByTestId("notification-unread-count")).not.toBeInTheDocument()
  })

  it("sin notifications.read no hay campana ni se consulta el contador", async () => {
    const api = mockApi({ ...UNREAD(5) })
    renderRoute("/", { session: authResponse({ permissions: ["products.read"] }) })
    await screen.findByText(/Plataforma de gestión y trazabilidad logística/)
    expect(screen.queryByTestId("notification-bell")).not.toBeInTheDocument()
    expect(api.calls("GET /notifications/unread-count")).toHaveLength(0)
  })

  it("al abrirla lista las últimas, permite marcar una como leída y actualiza el contador", async () => {
    const user = userEvent.setup()
    let unread = 2
    const items = [
      makeNotification({ id: "n-1" }),
      makeNotification({
        id: "n-2",
        title: "Envío despachado",
        event_type: "shipment.dispatched",
        body: "El envío ENV-000001 salió del depósito.",
        entity_type: "shipment",
        entity_id: "sh-1",
        read_at: "2026-12-21T09:00:00Z",
      }),
    ]
    const api = mockApi({
      "GET /notifications/unread-count": () => jsonResponse({ unread }),
      "GET /notifications": () => jsonResponse(page(items)),
      "POST /notifications/n-1/read": () => {
        unread = 1
        items[0] = { ...items[0], read_at: "2026-12-21T10:05:00Z" }
        return jsonResponse(items[0])
      },
    })
    renderRoute("/")
    await user.click(await screen.findByRole("button", { name: "Notificaciones: 2 sin leer" }))
    const first = await screen.findByTestId("notification-item-n-1")
    expect(first).toHaveAttribute("data-unread", "true")
    expect(within(first).getByText("Se abrió la incidencia INC-000001.")).toBeInTheDocument()
    expect(screen.getByTestId("notification-item-n-2")).toHaveAttribute("data-unread", "false")
    // La notificación ya leída no ofrece "marcar como leída".
    expect(
      within(screen.getByTestId("notification-item-n-2")).queryByRole("button", {
        name: "Marcar como leída",
      })
    ).not.toBeInTheDocument()

    await user.click(within(first).getByRole("button", { name: "Marcar como leída" }))
    await waitFor(() => expect(api.calls("POST /notifications/n-1/read")).toHaveLength(1))
    expect(
      await screen.findByRole("button", { name: "Notificaciones: 1 sin leer" })
    ).toBeInTheDocument()
    expect(await screen.findByTestId("notification-item-n-1")).toHaveAttribute(
      "data-unread",
      "false"
    )
  })

  it("«Marcar todas como leídas» llama al backend y deja el contador en cero", async () => {
    const user = userEvent.setup()
    let unread = 4
    const api = mockApi({
      "GET /notifications/unread-count": () => jsonResponse({ unread }),
      "GET /notifications": page([makeNotification()]),
      "POST /notifications/read-all": () => {
        unread = 0
        return jsonResponse({ updated: 4 })
      },
    })
    renderRoute("/")
    await user.click(await screen.findByRole("button", { name: "Notificaciones: 4 sin leer" }))
    await user.click(await screen.findByRole("button", { name: "Marcar todas como leídas" }))
    await waitFor(() => expect(api.calls("POST /notifications/read-all")).toHaveLength(1))
    expect(await screen.findByRole("button", { name: "Notificaciones" })).toBeInTheDocument()
  })

  it("la bandeja vacía y el error de carga se muestran sin romper la cabecera", async () => {
    const user = userEvent.setup()
    mockApi({ ...UNREAD(0), "GET /notifications": page([]) })
    renderRoute("/")
    await user.click(await screen.findByRole("button", { name: "Notificaciones" }))
    expect(await screen.findByText("No tenés notificaciones.")).toBeInTheDocument()
    expect(screen.getByRole("link", { name: "Ver todas" })).toHaveAttribute(
      "href",
      "/notificaciones"
    )
    expect(screen.getByRole("link", { name: "Preferencias" })).toHaveAttribute(
      "href",
      "/notificaciones/preferencias"
    )
  })

  it("si la lista falla muestra el error con reintento", async () => {
    const user = userEvent.setup()
    mockApi({ ...UNREAD(1), "GET /notifications": () => apiError(500, "internal_error") })
    renderRoute("/")
    await user.click(await screen.findByRole("button", { name: "Notificaciones: 1 sin leer" }))
    expect(await screen.findByText("No se pudieron cargar las notificaciones.")).toBeInTheDocument()
  })

  it("un usuario de cliente con notifications.read también ve la campana", async () => {
    mockApi({ ...UNREAD(1), "GET /notifications": page([]) })
    renderRoute("/", {
      session: authResponse({
        user_type: "external",
        permissions: ["notifications.read", "orders.read"],
      }),
    })
    expect(
      await screen.findByRole("button", { name: "Notificaciones: 1 sin leer" })
    ).toBeInTheDocument()
  })
})

describe("Página /notificaciones", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("pagina, filtra por no leídas y vuelve a la primera página al filtrar", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      ...UNREAD(2),
      "GET /notifications": (request) => {
        const params = new URLSearchParams(request.search)
        const only = params.get("unread_only") === "true"
        const current = Number(params.get("page") ?? "1")
        return jsonResponse({
          items: [makeNotification({ id: `n-${only ? "u" : current}` })],
          page: current,
          page_size: 20,
          total: only ? 1 : 45,
          pages: only ? 1 : 3,
        })
      },
    })
    renderRoute("/notificaciones")
    await screen.findByTestId("notification-item-n-1")
    expect(screen.getByText(/45/)).toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: /Siguiente|página siguiente/i }))
    await screen.findByTestId("notification-item-n-2")
    expect(new URLSearchParams(api.calls("GET /notifications").at(-1)?.search).get("page")).toBe(
      "2"
    )

    await user.click(screen.getByRole("checkbox", { name: "Solo no leídas" }))
    await screen.findByTestId("notification-item-n-u")
    const last = new URLSearchParams(api.calls("GET /notifications").at(-1)?.search)
    expect(last.get("unread_only")).toBe("true")
    expect(last.get("page")).toBe("1")
  })

  it("muestra el estado vacío (con y sin filtro)", async () => {
    const user = userEvent.setup()
    mockApi({ ...UNREAD(0), "GET /notifications": page([]) })
    renderRoute("/notificaciones")
    expect(await screen.findByText("No tenés notificaciones.")).toBeInTheDocument()
    await user.click(screen.getByRole("checkbox", { name: "Solo no leídas" }))
    expect(await screen.findByText("No tenés notificaciones sin leer.")).toBeInTheDocument()
  })

  it("marcar una como leída muestra el error del backend si falla", async () => {
    const user = userEvent.setup()
    mockApi({
      ...UNREAD(1),
      "GET /notifications": page([makeNotification()]),
      "POST /notifications/n-1/read": () => apiError(404, "not_found"),
    })
    renderRoute("/notificaciones")
    const item = await screen.findByTestId("notification-item-n-1")
    await user.click(within(item).getByRole("button", { name: "Marcar como leída" }))
    expect(await screen.findByRole("alert")).toBeInTheDocument()
  })

  it("«Marcar todas» está deshabilitado sin no leídas", async () => {
    mockApi({ ...UNREAD(0), "GET /notifications": page([makeNotification({ read_at: "x" })]) })
    renderRoute("/notificaciones")
    await screen.findByTestId("notification-item-n-1")
    expect(await screen.findByRole("button", { name: "Marcar todas como leídas" })).toBeDisabled()
  })

  it("el detalle de la entidad enlaza a su pantalla y marca como leída al abrirlo", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      ...UNREAD(1),
      "GET /notifications": page([makeNotification()]),
      "POST /notifications/n-1/read": makeNotification({ read_at: "2026-12-21T10:01:00Z" }),
      "GET /incidents/inc-1": () => apiError(404, "not_found"),
    })
    renderRoute("/notificaciones")
    const item = await screen.findByTestId("notification-item-n-1")
    const link = within(item).getByRole("link", { name: "Ver detalle" })
    expect(link).toHaveAttribute("href", "/incidencias/inc-1")
    await user.click(link)
    await waitFor(() => expect(api.calls("POST /notifications/n-1/read")).toHaveLength(1))
  })

  it("sin notifications.read la ruta redirige a /403", async () => {
    mockApi({})
    renderRoute("/notificaciones", {
      session: authResponse({ permissions: ["products.read"] }),
    })
    expect(await screen.findByRole("heading", { name: "Sin permisos" })).toBeInTheDocument()
  })
})

describe("Preferencias de notificación", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("avisa que el correo no está configurado (email_available = false)", async () => {
    mockApi({ ...UNREAD(0), "GET /notification-preferences": makePreferences() })
    renderRoute("/notificaciones/preferencias")
    const notice = await screen.findByTestId("email-not-configured")
    expect(notice).toHaveTextContent("El correo electrónico no está configurado")
    expect(notice).toHaveTextContent(/no se enviará ningún email/)
  })

  it("con SMTP configurado no muestra la alerta", async () => {
    mockApi({
      ...UNREAD(0),
      "GET /notification-preferences": makePreferences({ email_available: true }),
    })
    renderRoute("/notificaciones/preferencias")
    await screen.findByRole("table", { name: "Preferencias de notificación" })
    expect(screen.queryByTestId("email-not-configured")).not.toBeInTheDocument()
  })

  it("respeta los valores por defecto: aplicación activa, correo inactivo", async () => {
    mockApi({ ...UNREAD(0), "GET /notification-preferences": makePreferences() })
    renderRoute("/notificaciones/preferencias")
    await screen.findByRole("table", { name: "Preferencias de notificación" })
    for (const event of NOTIFICATION_EVENT_TYPES) {
      expect(screen.getByTestId(`preference-${event}-in_app`)).toBeChecked()
      expect(screen.getByTestId(`preference-${event}-email`)).not.toBeChecked()
    }
    expect(screen.getAllByRole("checkbox")).toHaveLength(NOTIFICATION_EVENT_TYPES.length * 2)
  })

  it("al guardar envía todas las combinaciones con los cambios y confirma", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      ...UNREAD(0),
      "GET /notification-preferences": makePreferences(),
      "PUT /notification-preferences": (request) => {
        const body = request.body as {
          items: { event_type: string; channel: string; enabled: boolean }[]
        }
        return jsonResponse(
          makePreferences({}, (event, channel) => {
            const sent = body.items.find((i) => i.event_type === event && i.channel === channel)
            return sent?.enabled ?? false
          })
        )
      },
    })
    renderRoute("/notificaciones/preferencias")
    await screen.findByRole("table", { name: "Preferencias de notificación" })
    await user.click(screen.getByTestId("preference-incident.opened-email"))
    await user.click(screen.getByTestId("preference-order.approved-in_app"))
    await user.click(screen.getByRole("button", { name: "Guardar preferencias" }))
    expect(await screen.findByText("Preferencias guardadas.")).toBeInTheDocument()

    const body = api.calls("PUT /notification-preferences")[0].body as {
      items: { event_type: string; channel: string; enabled: boolean }[]
    }
    expect(body.items).toHaveLength(NOTIFICATION_EVENT_TYPES.length * 2)
    const find = (event: string, channel: string) =>
      body.items.find((i) => i.event_type === event && i.channel === channel)?.enabled
    expect(find("incident.opened", "email")).toBe(true)
    expect(find("order.approved", "in_app")).toBe(false)
    expect(find("incident.resolved", "in_app")).toBe(true)
    expect(find("incident.resolved", "email")).toBe(false)
    // Tras guardar, el formulario refleja lo guardado.
    expect(screen.getByTestId("preference-incident.opened-email")).toBeChecked()
  })

  it("si el backend rechaza el guardado muestra el error y no confirma", async () => {
    const user = userEvent.setup()
    mockApi({
      ...UNREAD(0),
      "GET /notification-preferences": makePreferences(),
      "PUT /notification-preferences": () => apiError(422, "validation_error", "Datos inválidos"),
    })
    renderRoute("/notificaciones/preferencias")
    await screen.findByRole("table", { name: "Preferencias de notificación" })
    await user.click(screen.getByRole("button", { name: "Guardar preferencias" }))
    expect(await screen.findByText(/Datos inválidos/)).toBeInTheDocument()
    expect(screen.queryByText("Preferencias guardadas.")).not.toBeInTheDocument()
  })

  it("muestra los valores guardados por el usuario", async () => {
    mockApi({
      ...UNREAD(0),
      "GET /notification-preferences": makePreferences({}, (event, channel) =>
        event === "incident.opened" ? channel === "email" : channel === "in_app"
      ),
    })
    renderRoute("/notificaciones/preferencias")
    await screen.findByRole("table", { name: "Preferencias de notificación" })
    expect(screen.getByTestId("preference-incident.opened-email")).toBeChecked()
    expect(screen.getByTestId("preference-incident.opened-in_app")).not.toBeChecked()
  })
})

describe("Etiquetas y enlaces de notificaciones", () => {
  it("todos los tipos de evento del backend tienen etiqueta en español", () => {
    for (const event of NOTIFICATION_EVENT_TYPES) {
      expect(eventLabel(event)).not.toBe(event)
    }
    expect(eventLabel("otro.evento")).toBe("otro.evento")
  })

  it("enlaza las entidades que tienen pantalla y no inventa rutas para las demás", () => {
    expect(entityPath("receipt", "r-1")).toBe("/recepciones/r-1")
    expect(entityPath("shipment", "s-1")).toBe("/envios/s-1")
    expect(entityPath("incident", "i-1")).toBe("/incidencias/i-1")
    expect(entityPath("incident", null)).toBeNull()
    expect(entityPath(null, "x")).toBeNull()
    expect(entityPath("algo_desconocido", "x")).toBeNull()
    expect(entityPath("receipt", "a/b?c")).toBe("/recepciones/a%2Fb%3Fc")
  })

  // Defecto F-2: el backend emite `operation_request`, `picking_order` y `delivery_attempt`
  // (modules/approvals, picking, deliveries) y notification-labels.ts solo conoce `order`, que
  // el backend no emite: los avisos de aprobación, rechazo, preparación y entrega no enlazan.
  it("F-2: enlaza las entidades que el backend realmente emite", () => {
    expect(entityPath("operation_request", "rq-1")).toBe("/solicitudes/rq-1")
  })
})
