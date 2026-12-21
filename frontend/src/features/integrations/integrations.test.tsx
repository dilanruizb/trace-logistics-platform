import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { filterNavigation, navigation } from "@/layouts/navigation"
import { makeCustomer } from "@/test/catalog-fixtures"
import { apiError, mockApi, page } from "@/test/fetch-mock"
import { makeDelivery, makeEndpoint, makeStatus } from "@/test/notification-fixtures"
import { authResponse, jsonResponse, renderRoute } from "@/test/render"
import { PERMISSION_CODES, type PermissionCode } from "@/types/auth"

const BASE = {
  "GET /notifications/unread-count": { unread: 0 },
  "GET /integrations/status": makeStatus(),
  "GET /integrations/endpoints": page([makeEndpoint()]),
  "GET /integrations/deliveries": page([makeDelivery()]),
}

describe("Integraciones", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("muestra el estado real de los canales: «SMTP no configurado» cuando falta", async () => {
    mockApi(BASE)
    renderRoute("/integraciones")
    const status = await screen.findByTestId("integration-status")
    expect(await within(status).findByText("SMTP no configurado")).toBeInTheDocument()
    expect(within(status).getByText(/no se envían correos/)).toBeInTheDocument()
    expect(within(status).queryByText("SMTP configurado")).not.toBeInTheDocument()
    expect(within(status).getByText("Disponible")).toBeInTheDocument()
  })

  it("con SMTP configurado lo informa y no muestra el aviso", async () => {
    mockApi({
      ...BASE,
      "GET /integrations/status": makeStatus({ email: { configured: true } }),
    })
    renderRoute("/integraciones")
    const status = await screen.findByTestId("integration-status")
    expect(await within(status).findByText("SMTP configurado")).toBeInTheDocument()
    expect(within(status).queryByText("SMTP no configurado")).not.toBeInTheDocument()
  })

  it("si no se puede consultar el estado no inventa que todo funciona", async () => {
    mockApi({ ...BASE, "GET /integrations/status": () => apiError(500, "internal_error") })
    renderRoute("/integraciones")
    const status = await screen.findByTestId("integration-status")
    expect(
      await within(status).findByText("No se pudo consultar el estado de los canales.")
    ).toBeInTheDocument()
    expect(within(status).queryByText("SMTP configurado")).not.toBeInTheDocument()
  })

  it("lista los endpoints con el NOMBRE de la variable del secreto, nunca un secreto", async () => {
    mockApi(BASE)
    renderRoute("/integraciones")
    const table = await screen.findByRole("table", { name: "Endpoints de integración" })
    const row = await within(table).findByTestId("integration-endpoint-ep-1")
    expect(within(row).getByText("ERP Norte")).toBeInTheDocument()
    expect(within(row).getByText("https://erp.norte.example/hooks/trace")).toBeInTheDocument()
    expect(within(row).getByText("WEBHOOK_SECRET_NORTE")).toBeInTheDocument()
    expect(within(row).getByText(/Incidencia abierta, Envío despachado/)).toBeInTheDocument()
  })

  it("el alta no pide ni envía secretos: solo el nombre de la variable", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      ...BASE,
      "GET /integrations/endpoints": page([]),
      "GET /customers": page([makeCustomer()]),
      "POST /integrations/endpoints": (request) =>
        jsonResponse(makeEndpoint({ ...(request.body as object), id: "ep-2" }), 201),
    })
    renderRoute("/integraciones")
    await user.click(await screen.findByRole("button", { name: "Nuevo endpoint" }))
    const dialog = within(await screen.findByRole("dialog"))
    const form = within(dialog.getByRole("form", { name: "Endpoint de integración" }))

    // No hay ningún campo de tipo contraseña ni etiqueta que pida «el secreto» como valor.
    expect(document.querySelector('input[type="password"]')).toBeNull()
    expect(form.queryByLabelText(/^Secreto$/i)).not.toBeInTheDocument()
    expect(form.getByLabelText("Variable de entorno del secreto")).toBeInTheDocument()
    expect(form.getByText(/Es solo el NOMBRE de la variable/)).toBeInTheDocument()
    expect(form.getByText(/Nunca escribas el secreto aquí/)).toBeInTheDocument()

    await user.click(form.getByRole("button", { name: "Crear endpoint" }))
    expect(await form.findByText("Elegí el cliente.")).toBeInTheDocument()
    expect(form.getByText("Ingresá el nombre.")).toBeInTheDocument()
    expect(form.getByText("Ingresá la URL.")).toBeInTheDocument()
    expect(form.getByText("Elegí al menos un evento.")).toBeInTheDocument()
    expect(api.calls("POST /integrations/endpoints")).toHaveLength(0)

    await user.selectOptions(await form.findByRole("combobox", { name: /Cliente/ }), "c-1")
    await user.type(form.getByLabelText(/Nombre/), "ERP Norte")
    await user.type(form.getByLabelText(/URL/), "no es una url")
    await user.type(form.getByLabelText("Variable de entorno del secreto"), "minuscula")
    await user.click(form.getByRole("button", { name: "Crear endpoint" }))
    expect(await form.findByText("Ingresá una URL válida (https://...).")).toBeInTheDocument()
    expect(form.getByText(/Solo mayúsculas, números y guion bajo/)).toBeInTheDocument()

    await user.clear(form.getByLabelText(/URL/))
    await user.type(form.getByLabelText(/URL/), "https://erp.norte.example/hook")
    await user.clear(form.getByLabelText("Variable de entorno del secreto"))
    await user.type(form.getByLabelText("Variable de entorno del secreto"), "WEBHOOK_SECRET_NORTE")
    await user.click(form.getByRole("checkbox", { name: "Incidencia abierta" }))
    await user.click(form.getByRole("button", { name: "Crear endpoint" }))
    await waitFor(() => expect(api.calls("POST /integrations/endpoints")).toHaveLength(1))
    const body = api.calls("POST /integrations/endpoints")[0].body as Record<string, unknown>
    expect(body).toEqual({
      customer_id: "c-1",
      name: "ERP Norte",
      url: "https://erp.norte.example/hook",
      secret_env: "WEBHOOK_SECRET_NORTE",
      event_types: ["incident.opened"],
      is_active: true,
    })
    expect(Object.keys(body).some((key) => /^secret$|password|token/i.test(key))).toBe(false)
  })

  it("muestra los errores del backend (variable no definida, host no permitido) en su campo", async () => {
    const user = userEvent.setup()
    mockApi({
      ...BASE,
      "GET /integrations/endpoints": page([]),
      "GET /customers": page([makeCustomer()]),
      "POST /integrations/endpoints": () =>
        apiError(
          422,
          "secret_env_not_set",
          "La variable de entorno X no está definida en el servidor.",
          {
            errors: {
              json: { secret_env: ["La variable de entorno X no está definida en el servidor."] },
            },
          }
        ),
    })
    renderRoute("/integraciones")
    await user.click(await screen.findByRole("button", { name: "Nuevo endpoint" }))
    const form = within(await screen.findByRole("form", { name: "Endpoint de integración" }))
    await user.selectOptions(await form.findByRole("combobox", { name: /Cliente/ }), "c-1")
    await user.type(form.getByLabelText(/Nombre/), "ERP")
    await user.type(form.getByLabelText(/URL/), "https://erp.example/hook")
    await user.type(form.getByLabelText("Variable de entorno del secreto"), "X")
    await user.click(form.getByRole("checkbox", { name: "Incidencia abierta" }))
    await user.click(form.getByRole("button", { name: "Crear endpoint" }))
    expect(
      await form.findByText("La variable de entorno X no está definida en el servidor.")
    ).toBeInTheDocument()
  })

  it("«Probar» envía el ping y muestra el resultado real (éxito y falla)", async () => {
    const user = userEvent.setup()
    const results = [
      { ok: true, status_code: 200, error: null, duration_ms: 42, event_id: "e-1" },
      { ok: false, status_code: 500, error: "HTTP 500", duration_ms: 12, event_id: "e-2" },
      {
        ok: false,
        status_code: null,
        error: "Error de conexión: ConnectionRefusedError",
        duration_ms: 3,
        event_id: "e-3",
      },
    ]
    const api = mockApi({
      ...BASE,
      "POST /integrations/endpoints/ep-1/test": () => jsonResponse(results.shift()),
    })
    renderRoute("/integraciones")
    const test = await screen.findByTestId("integration-test-ep-1")
    await user.click(test)
    const result = await screen.findByTestId("integration-test-result-ep-1")
    expect(result).toHaveTextContent("Prueba exitosa. Código HTTP 200. 42 ms.")
    await user.click(test)
    await waitFor(() =>
      expect(screen.getByTestId("integration-test-result-ep-1")).toHaveTextContent(
        "La prueba falló. Código HTTP 500. HTTP 500"
      )
    )
    await user.click(test)
    await waitFor(() =>
      expect(screen.getByTestId("integration-test-result-ep-1")).toHaveTextContent(
        "Error de conexión: ConnectionRefusedError"
      )
    )
    expect(api.calls("POST /integrations/endpoints/ep-1/test")).toHaveLength(3)
  })

  it("si el propio endpoint de prueba responde con error de API lo informa", async () => {
    const user = userEvent.setup()
    mockApi({
      ...BASE,
      "POST /integrations/endpoints/ep-1/test": () => apiError(404, "not_found"),
    })
    renderRoute("/integraciones")
    await user.click(await screen.findByTestId("integration-test-ep-1"))
    expect(await screen.findByTestId("integration-test-result-ep-1")).toHaveTextContent(
      /La prueba falló/
    )
  })

  it("desactiva con confirmación (PATCH is_active=false)", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      ...BASE,
      "PATCH /integrations/endpoints/ep-1": makeEndpoint({ is_active: false }),
    })
    renderRoute("/integraciones")
    await user.click(await screen.findByRole("button", { name: "Desactivar ERP Norte" }))
    const dialog = within(await screen.findByRole("alertdialog"))
    await user.click(dialog.getByRole("button", { name: "Desactivar" }))
    await waitFor(() => expect(api.calls("PATCH /integrations/endpoints/ep-1")).toHaveLength(1))
    expect(api.calls("PATCH /integrations/endpoints/ep-1")[0].body).toEqual({ is_active: false })
  })

  it("lista las entregas con estado, intentos y último error, y filtra por estado", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      ...BASE,
      "GET /integrations/deliveries": (request) => {
        const status = new URLSearchParams(request.search).get("status")
        return jsonResponse(
          page(
            status === "FAILED"
              ? [
                  makeDelivery({
                    id: "d-2",
                    status: "FAILED",
                    attempts: 6,
                    last_status_code: 500,
                    last_error: "HTTP 500",
                  }),
                ]
              : [makeDelivery(), makeDelivery({ id: "d-3", status: "PENDING", attempts: 2 })]
          )
        )
      },
    })
    renderRoute("/integraciones")
    const table = await screen.findByRole("table", { name: "Entregas de integración" })
    expect(await within(table).findByTestId("integration-delivery-d-1")).toHaveTextContent(
      "Enviada"
    )
    expect(within(table).getByTestId("integration-delivery-d-3")).toHaveTextContent("Pendiente")
    // Lo enviado o pendiente no se puede reintentar.
    expect(screen.queryByTestId("integration-retry-d-1")).not.toBeInTheDocument()
    expect(screen.queryByTestId("integration-retry-d-3")).not.toBeInTheDocument()

    await user.selectOptions(screen.getByLabelText("Estado de la entrega"), "FAILED")
    const failed = await screen.findByTestId("integration-delivery-d-2")
    expect(failed).toHaveTextContent("Fallida")
    expect(failed).toHaveTextContent("[500] HTTP 500")
    expect(
      new URLSearchParams(api.calls("GET /integrations/deliveries").at(-1)?.search).get("status")
    ).toBe("FAILED")
  })

  it("reintenta una entrega fallida (POST retry) y refresca la lista", async () => {
    const user = userEvent.setup()
    let status: "FAILED" | "PENDING" = "FAILED"
    const api = mockApi({
      ...BASE,
      "GET /integrations/deliveries": () =>
        jsonResponse(
          page([makeDelivery({ id: "d-2", status, attempts: status === "FAILED" ? 6 : 0 })])
        ),
      "POST /integrations/deliveries/d-2/retry": () => {
        status = "PENDING"
        return jsonResponse(makeDelivery({ id: "d-2", status: "PENDING", attempts: 0 }))
      },
    })
    renderRoute("/integraciones")
    await user.click(await screen.findByTestId("integration-retry-d-2"))
    await waitFor(() =>
      expect(api.calls("POST /integrations/deliveries/d-2/retry")).toHaveLength(1)
    )
    expect(await screen.findByTestId("integration-delivery-d-2")).toHaveTextContent("Pendiente")
    expect(screen.queryByTestId("integration-retry-d-2")).not.toBeInTheDocument()
  })

  it("muestra el 409 del backend si la entrega ya no se puede reintentar", async () => {
    const user = userEvent.setup()
    mockApi({
      ...BASE,
      "GET /integrations/deliveries": page([makeDelivery({ id: "d-2", status: "FAILED" })]),
      "POST /integrations/deliveries/d-2/retry": () =>
        apiError(
          409,
          "delivery_not_retryable",
          "Solo se pueden reintentar las entregas en estado FAILED."
        ),
    })
    renderRoute("/integraciones")
    await user.click(await screen.findByTestId("integration-retry-d-2"))
    expect(await screen.findByText(/Solo se pueden reintentar/)).toBeInTheDocument()
  })

  // Defecto F-1: el backend solo reintenta entregas FAILED (409 delivery_not_retryable en
  // cualquier otro estado, `integrations/services.py::retry_delivery`) pero la pantalla ofrece
  // «Reintentar» también para SKIPPED (`integrations-page.tsx`, botón de la tabla de entregas).
  it("F-1: no ofrece «Reintentar» en entregas SKIPPED (el backend responde 409)", async () => {
    mockApi({
      ...BASE,
      "GET /integrations/deliveries": page([
        makeDelivery({ id: "d-4", status: "SKIPPED", last_error: "El endpoint está inactivo." }),
      ]),
    })
    renderRoute("/integraciones")
    await screen.findByTestId("integration-delivery-d-4")
    expect(screen.queryByTestId("integration-retry-d-4")).not.toBeInTheDocument()
  })

  it("sin entregas ni endpoints muestra los estados vacíos", async () => {
    mockApi({
      ...BASE,
      "GET /integrations/endpoints": page([]),
      "GET /integrations/deliveries": page([]),
    })
    renderRoute("/integraciones")
    expect(await screen.findByText("Todavía no hay endpoints configurados.")).toBeInTheDocument()
    expect(await screen.findByText("No hay entregas que coincidan.")).toBeInTheDocument()
  })
})

describe("Integraciones: permisos y navegación", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  const labels = (permissions: PermissionCode[], isExternal = false) => {
    const set = new Set<string>(permissions)
    return filterNavigation(navigation, (p) => set.has(p), { isExternal }).flatMap((s) =>
      s.items.map((i) => i.label)
    )
  }

  it("el menú muestra Integraciones solo con integrations.manage y a usuarios internos", () => {
    expect(labels([...PERMISSION_CODES])).toContain("Integraciones")
    expect(labels(["notifications.read"])).not.toContain("Integraciones")
    expect(labels(["notifications.read"])).toContain("Notificaciones")
    expect(labels(["integrations.manage"], true)).not.toContain("Integraciones")
    expect(labels(["notifications.read"], true)).toContain("Notificaciones")
    expect(labels([])).not.toContain("Notificaciones")
  })

  it("la entrada del menú apunta a las rutas esperadas", () => {
    const items = navigation.flatMap((s) => s.items)
    const byLabel = new Map(items.map((i) => [i.label, i]))
    expect(byLabel.get("Integraciones")).toMatchObject({
      to: "/integraciones",
      permission: "integrations.manage",
      internalOnly: true,
    })
    expect(byLabel.get("Notificaciones")).toMatchObject({
      to: "/notificaciones",
      permission: "notifications.read",
    })
  })

  it("un interno sin integrations.manage no entra a /integraciones (403) y no llama a la API", async () => {
    const api = mockApi({ ...BASE })
    renderRoute("/integraciones", {
      session: authResponse({ permissions: ["notifications.read", "orders.read"] }),
    })
    expect(await screen.findByRole("heading", { name: "Sin permisos" })).toBeInTheDocument()
    expect(api.calls("GET /integrations/endpoints")).toHaveLength(0)
    expect(api.calls("GET /integrations/status")).toHaveLength(0)
  })

  it("un usuario de cliente no entra a /integraciones aunque tenga el permiso", async () => {
    const api = mockApi({ ...BASE })
    renderRoute("/integraciones", {
      session: authResponse({
        user_type: "external",
        permissions: ["integrations.manage", "notifications.read"],
      }),
    })
    expect(await screen.findByRole("heading", { name: "Sin permisos" })).toBeInTheDocument()
    expect(api.calls("GET /integrations/endpoints")).toHaveLength(0)
  })

  it("el backend es la autoridad: un 403 al listar se muestra como error, no como datos", async () => {
    mockApi({
      ...BASE,
      "GET /integrations/endpoints": () => apiError(403, "internal_user_required"),
    })
    renderRoute("/integraciones")
    expect(await screen.findByText("No se pudieron cargar los endpoints.")).toBeInTheDocument()
  })
})
