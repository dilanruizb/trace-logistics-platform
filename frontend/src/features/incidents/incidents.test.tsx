import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { reportIncidentUrl } from "@/lib/incident-labels"
import { makeProduct } from "@/test/catalog-fixtures"
import { apiError, mockApi, page } from "@/test/fetch-mock"
import {
  makeIncident,
  makeIncidentComment,
  makeIncidentEvent,
  makeIncidentEvidence,
  makeIncidentResolution,
  makeIncidentType,
  makeSummary,
} from "@/test/incident-fixtures"
import { makeOrder } from "@/test/order-fixtures"
import { authResponse, renderRoute } from "@/test/render"

const CUSTOMER_USER = {
  user_type: "external" as const,
  customer: { id: "c-1", business_name: "Distribuidora Norte S.A." },
  roles: [{ id: 5, name: "CUSTOMER_USER", customer_id: "c-1" }],
  permissions: ["incidents.read", "incidents.create"],
}

const listRoutes = (items = [makeIncident()]) => ({
  "GET /incidents": page(items),
  "GET /incidents/summary": makeSummary(),
  "GET /incident-types": [makeIncidentType()],
})

function detailRoutes(incident = makeIncident(), extra: Parameters<typeof mockApi>[0] = {}) {
  return {
    [`GET /incidents/${incident.id}`]: incident,
    [`GET /incidents/${incident.id}/timeline`]: [makeIncidentEvent()],
    [`GET /incidents/${incident.id}/comments`]: [makeIncidentComment()],
    ...extra,
  }
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe("Listado de incidencias", () => {
  it("muestra el resumen, las filas y consulta solo las abiertas por defecto", async () => {
    const api = mockApi(listRoutes())
    renderRoute("/incidencias")

    expect(await screen.findByRole("link", { name: "INC-000001" })).toHaveAttribute(
      "href",
      "/incidencias/inc-1"
    )
    expect(screen.getByRole("button", { name: "Abierta: 2" })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Prioridad crítica: 1" })).toBeInTheDocument()
    const first = api.calls("GET /incidents")[0]
    expect(first.search).toContain("open_only=true")
    expect(first.search).not.toContain("mine")
    expect(screen.getByRole("link", { name: /Reportar incidencia/ })).toHaveAttribute(
      "href",
      "/incidencias/nueva"
    )
    expect(screen.getByRole("link", { name: /Tipos de incidencia/ })).toHaveAttribute(
      "href",
      "/incidencias/tipos"
    )
  })

  it("la pestaña «Mías» pide mine=true y «Todas» no filtra", async () => {
    const user = userEvent.setup()
    const api = mockApi(listRoutes())
    renderRoute("/incidencias")
    await screen.findByRole("link", { name: "INC-000001" })

    await user.click(screen.getByRole("tab", { name: "Mías" }))
    await waitFor(() =>
      expect(api.calls("GET /incidents").some((c) => c.search.includes("mine=true"))).toBe(true)
    )
    await user.click(screen.getByRole("tab", { name: "Todas" }))
    await waitFor(() => {
      const last = api.calls("GET /incidents").at(-1)!
      expect(last.search).not.toContain("mine")
      expect(last.search).not.toContain("open_only")
    })
  })

  it("muestra un estado vacío y el error de la API", async () => {
    mockApi({ ...listRoutes([]) })
    const { unmount } = renderRoute("/incidencias")
    expect(await screen.findByText("No hay incidencias abiertas.")).toBeInTheDocument()
    unmount()

    mockApi({
      "GET /incidents": () => apiError(500, "internal_error", "falló"),
      "GET /incidents/summary": makeSummary(),
      "GET /incident-types": [],
    })
    renderRoute("/incidencias")
    expect(await screen.findByText("No se pudieron cargar las incidencias.")).toBeInTheDocument()
  })

  it("el cliente no ve la columna de cliente ni el acceso a tipos", async () => {
    mockApi(listRoutes())
    renderRoute("/incidencias", { session: authResponse(CUSTOMER_USER) })
    await screen.findByRole("link", { name: "INC-000001" })
    expect(screen.queryByRole("columnheader", { name: "Cliente" })).not.toBeInTheDocument()
    expect(screen.queryByRole("link", { name: /Tipos de incidencia/ })).not.toBeInTheDocument()
  })

  it("sin incidents.create no ofrece reportar", async () => {
    mockApi(listRoutes())
    renderRoute("/incidencias", { session: authResponse({ permissions: ["incidents.read"] }) })
    await screen.findByRole("link", { name: "INC-000001" })
    expect(screen.queryByRole("link", { name: /Reportar incidencia/ })).not.toBeInTheDocument()
  })

  it("sin incidents.read la ruta responde 403", async () => {
    mockApi(listRoutes())
    renderRoute("/incidencias", { session: authResponse({ permissions: ["orders.read"] }) })
    expect(await screen.findByRole("heading", { name: "Sin permisos" })).toBeInTheDocument()
    expect(screen.queryByRole("heading", { name: "Incidencias" })).not.toBeInTheDocument()
  })
})

describe("Detalle de incidencia", () => {
  it("muestra datos, operación relacionada enlazada, línea de tiempo y comentarios", async () => {
    mockApi(
      detailRoutes(
        makeIncident({
          assignee: { id: "u-2", full_name: "Sergio Supervisor" },
          status: "ASSIGNED",
          available_actions: [],
        })
      )
    )
    renderRoute("/incidencias/inc-1")
    expect(await screen.findByRole("heading", { name: "INC-000001" })).toBeInTheDocument()
    expect(screen.getByRole("link", { name: /Pedido PED-000001/ })).toHaveAttribute(
      "href",
      "/pedidos/o-1"
    )
    expect(screen.getByText("Sergio Supervisor")).toBeInTheDocument()
    expect(await screen.findByRole("list", { name: "Línea de tiempo" })).toBeInTheDocument()
    expect(await screen.findByText("Confirmo el faltante.")).toBeInTheDocument()
  })

  it("solo ofrece las acciones de available_actions", async () => {
    mockApi(
      detailRoutes(makeIncident({ available_actions: ["assign", "analyze", "change_priority"] }))
    )
    renderRoute("/incidencias/inc-1")
    await screen.findByRole("heading", { name: "INC-000001" })
    expect(screen.getByRole("button", { name: "Asignar" })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Pasar a análisis" })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Cambiar prioridad" })).toBeInTheDocument()
    for (const name of ["Resolver", "Cerrar", "Reabrir", "Reasignar", "Iniciar resolución"]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument()
    }
  })

  it("asignar consulta los responsables elegibles en /incidents/assignees", async () => {
    const user = userEvent.setup()
    const api = mockApi(
      detailRoutes(makeIncident({ available_actions: ["assign"] }), {
        "GET /incidents/assignees": { items: [{ id: "u-2", full_name: "Sergio Supervisor" }] },
      })
    )
    renderRoute("/incidencias/inc-1")
    await user.click(await screen.findByRole("button", { name: "Asignar" }))
    await screen.findByRole("dialog")
    await waitFor(() => expect(api.calls("GET /incidents/assignees")).toHaveLength(1))
    expect(api.calls("GET /incidents/assignees")[0].search).toContain("customer_id=c-1")
    expect(api.calls("GET /users")).toHaveLength(0)
  })

  it("pasar a análisis envía la transición", async () => {
    const user = userEvent.setup()
    const api = mockApi(
      detailRoutes(makeIncident({ available_actions: ["analyze"] }), {
        "POST /incidents/inc-1/transition": makeIncident({ status: "IN_ANALYSIS" }),
      })
    )
    renderRoute("/incidencias/inc-1")
    await user.click(await screen.findByRole("button", { name: "Pasar a análisis" }))
    const dialog = await screen.findByRole("alertdialog")
    await user.click(within(dialog).getByRole("button", { name: "Confirmar" }))
    await waitFor(() => expect(api.calls("POST /incidents/inc-1/transition")).toHaveLength(1))
    expect(api.calls("POST /incidents/inc-1/transition")[0].body).toEqual({ status: "IN_ANALYSIS" })
  })

  it("reabrir exige un motivo y lo envía", async () => {
    const user = userEvent.setup()
    const api = mockApi(
      detailRoutes(makeIncident({ status: "CLOSED", available_actions: ["reopen"] }), {
        "POST /incidents/inc-1/reopen": makeIncident({ status: "REOPENED" }),
      })
    )
    renderRoute("/incidencias/inc-1")
    await user.click(await screen.findByRole("button", { name: "Reabrir" }))
    const dialog = await screen.findByRole("dialog")
    await user.click(within(dialog).getByRole("button", { name: "Reabrir" }))
    expect(await within(dialog).findByText("Ingresá el motivo.")).toBeInTheDocument()
    expect(api.calls("POST /incidents/inc-1/reopen")).toHaveLength(0)

    await user.type(within(dialog).getByLabelText(/Motivo/), "Volvió a faltar mercadería")
    await user.click(within(dialog).getByRole("button", { name: "Reabrir" }))
    await waitFor(() => expect(api.calls("POST /incidents/inc-1/reopen")).toHaveLength(1))
    expect(api.calls("POST /incidents/inc-1/reopen")[0].body).toEqual({
      reason: "Volvió a faltar mercadería",
    })
  })

  it("cerrar muestra el error de segregación de funciones del backend", async () => {
    const user = userEvent.setup()
    mockApi(
      detailRoutes(makeIncident({ status: "RESOLVED", available_actions: ["close"] }), {
        "POST /incidents/inc-1/close": () =>
          apiError(409, "closure_requires_different_user", "mismo usuario"),
      })
    )
    renderRoute("/incidencias/inc-1")
    await user.click(await screen.findByRole("button", { name: "Cerrar" }))
    const dialog = await screen.findByRole("dialog")
    await user.click(within(dialog).getByRole("button", { name: "Cerrar incidencia" }))
    expect(
      await within(dialog).findByText(/otra persona distinta de quien la resolvió/)
    ).toBeInTheDocument()
  })

  it("resolver valida los campos y envía la referencia compensatoria", async () => {
    const user = userEvent.setup()
    const api = mockApi(
      detailRoutes(makeIncident({ status: "IN_RESOLUTION", available_actions: ["resolve"] }), {
        "POST /incidents/inc-1/resolve": makeIncident({ status: "RESOLVED" }),
      })
    )
    renderRoute("/incidencias/inc-1")
    await user.click(await screen.findByRole("button", { name: "Resolver" }))
    const dialog = await screen.findByRole("dialog")
    await user.click(within(dialog).getByRole("button", { name: "Resolver incidencia" }))
    expect(await within(dialog).findByText("Ingresá la causa.")).toBeInTheDocument()
    expect(within(dialog).getByText("Elegí el resultado.")).toBeInTheDocument()

    await user.type(within(dialog).getByLabelText(/Causa/), "Error de conteo")
    await user.type(within(dialog).getByLabelText(/Acción correctiva/), "Se repuso")
    await user.selectOptions(within(dialog).getByLabelText(/Resultado/), "COMPENSATED")
    await user.selectOptions(within(dialog).getByLabelText(/Registro compensatorio/), "RECEIPT")
    await user.type(within(dialog).getByLabelText(/Identificador del registro/), "r-9")
    await user.click(within(dialog).getByRole("button", { name: "Resolver incidencia" }))
    await waitFor(() => expect(api.calls("POST /incidents/inc-1/resolve")).toHaveLength(1))
    expect(api.calls("POST /incidents/inc-1/resolve")[0].body).toEqual({
      cause: "Error de conteo",
      corrective_action: "Se repuso",
      result: "COMPENSATED",
      notes: null,
      compensation_reference: { type: "RECEIPT", id: "r-9" },
    })
  })

  it("un comentario interno se envía con is_internal", async () => {
    const user = userEvent.setup()
    const api = mockApi(
      detailRoutes(makeIncident(), { "POST /incidents/inc-1/comments": makeIncidentComment() })
    )
    renderRoute("/incidencias/inc-1")
    await user.type(await screen.findByLabelText(/Nuevo comentario/), "Nota para el equipo")
    await user.click(screen.getByRole("checkbox", { name: "Comentario interno" }))
    await user.click(screen.getByRole("button", { name: "Comentar" }))
    await waitFor(() => expect(api.calls("POST /incidents/inc-1/comments")).toHaveLength(1))
    expect(api.calls("POST /incidents/inc-1/comments")[0].body).toEqual({
      body: "Nota para el equipo",
      is_internal: true,
    })
  })

  it("muestra la resolución y las evidencias, y anula una con motivo", async () => {
    const user = userEvent.setup()
    const api = mockApi(
      detailRoutes(
        makeIncident({
          status: "RESOLVED",
          resolutions: [
            makeIncidentResolution({
              compensation_reference_type: "RECEIPT",
              compensation_reference_id: "r-9",
            }),
          ],
          evidences: [makeIncidentEvidence()],
        }),
        { "POST /incidents/inc-1/evidences/ie-1/void": {} }
      )
    )
    renderRoute("/incidencias/inc-1")
    expect(await screen.findByText("Error de conteo en origen")).toBeInTheDocument()
    expect(screen.getByText(/Recepción r-9/)).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Descargar caja.jpg" })).toBeInTheDocument()

    await user.click(screen.getByRole("button", { name: "Anular caja.jpg" }))
    const dialog = await screen.findByRole("dialog")
    await user.type(within(dialog).getByLabelText(/Motivo/), "Foto equivocada")
    await user.click(within(dialog).getByRole("button", { name: "Anular evidencia" }))
    await waitFor(() =>
      expect(api.calls("POST /incidents/inc-1/evidences/ie-1/void")).toHaveLength(1)
    )
    expect(api.calls("POST /incidents/inc-1/evidences/ie-1/void")[0].body).toEqual({
      reason: "Foto equivocada",
    })
  })

  it("no ofrece subir evidencias en una incidencia cerrada", async () => {
    mockApi(detailRoutes(makeIncident({ status: "CLOSED" })))
    renderRoute("/incidencias/inc-1")
    await screen.findByRole("heading", { name: "INC-000001" })
    expect(screen.queryByLabelText("Adjuntar evidencias")).not.toBeInTheDocument()
  })

  it("el cliente no ve controles, comentarios internos ni eventos internos", async () => {
    mockApi(
      detailRoutes(
        makeIncident({
          available_actions: ["assign", "close"],
          evidences: [makeIncidentEvidence()],
        }),
        {
          "GET /incidents/inc-1/timeline": [
            makeIncidentEvent(),
            makeIncidentEvent({ id: "ev-2", event_type: "ASSIGNED", is_internal: true }),
          ],
          "GET /incidents/inc-1/comments": [
            makeIncidentComment(),
            makeIncidentComment({ id: "cm-2", body: "Nota reservada", is_internal: true }),
          ],
        }
      )
    )
    renderRoute("/incidencias/inc-1", { session: authResponse(CUSTOMER_USER) })
    expect(await screen.findByText("Confirmo el faltante.")).toBeInTheDocument()
    expect(screen.queryByText("Nota reservada")).not.toBeInTheDocument()
    expect(screen.queryByText("Asignada")).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Asignar" })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Cerrar" })).not.toBeInTheDocument()
    expect(screen.queryByRole("checkbox", { name: "Comentario interno" })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /Anular/ })).not.toBeInTheDocument()
  })

  it("un 404 fuera de alcance muestra el error sin datos", async () => {
    mockApi({ "GET /incidents/inc-9": () => apiError(404, "not_found", "no existe") })
    renderRoute("/incidencias/inc-9")
    expect(await screen.findByText("No se pudo cargar la incidencia.")).toBeInTheDocument()
  })
})

describe("Alta de incidencia", () => {
  const productsRoute = { "GET /products": page([makeProduct()]) }

  it("precarga cliente y operación relacionada desde la URL y envía el alta", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /incident-types": [makeIncidentType()],
      "GET /customers": page([]),
      "POST /incidents": makeIncident({ id: "inc-7" }),
      "GET /incidents/inc-7": makeIncident({ id: "inc-7" }),
      "GET /incidents/inc-7/timeline": [],
      "GET /incidents/inc-7/comments": [],
      ...productsRoute,
    })
    renderRoute("/incidencias/nueva?cliente=c-1&tipo=ORDER&id=o-1&numero=PED-000001")
    expect(await screen.findByText(/PED-000001/)).toBeInTheDocument()

    await screen.findByRole("option", { name: "Faltantes" })
    await user.selectOptions(screen.getByLabelText(/Tipo de incidencia/), "it-1")
    await user.type(screen.getByLabelText(/Título/), "Faltan cajas")
    await user.type(screen.getByLabelText(/Descripción/), "Faltan tres cajas")
    await user.click(screen.getByRole("button", { name: "Reportar incidencia" }))

    await waitFor(() => expect(api.calls("POST /incidents")).toHaveLength(1))
    const body = api.calls("POST /incidents")[0].body as Record<string, unknown>
    expect(body).toMatchObject({
      type_id: "it-1",
      customer_id: "c-1",
      title: "Faltan cajas",
      related: { type: "ORDER", id: "o-1" },
    })
    expect(await screen.findByRole("heading", { name: "INC-000001" })).toBeInTheDocument()
  })

  it("valida lo obligatorio y muestra errores 422 del backend en el campo", async () => {
    const user = userEvent.setup()
    mockApi({
      "GET /incident-types": [makeIncidentType()],
      "GET /customers": page([]),
      "POST /incidents": () =>
        apiError(422, "validation_error", "inválido", {
          errors: { json: { title: ["Título duplicado."] } },
        }),
    })
    renderRoute("/incidencias/nueva?cliente=c-1")
    await user.click(await screen.findByRole("button", { name: "Reportar incidencia" }))
    expect(await screen.findByText("Elegí el tipo de incidencia.")).toBeInTheDocument()
    expect(screen.getByText("Ingresá un título.")).toBeInTheDocument()

    await screen.findByRole("option", { name: "Faltantes" })
    await user.selectOptions(screen.getByLabelText(/Tipo de incidencia/), "it-1")
    await user.type(screen.getByLabelText(/Título/), "Repetido")
    await user.type(screen.getByLabelText(/Descripción/), "Detalle")
    await user.click(screen.getByRole("button", { name: "Reportar incidencia" }))
    expect(await screen.findByText("Título duplicado.")).toBeInTheDocument()
  })

  it("el cliente reporta sin enviar customer_id", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /incident-types": [makeIncidentType()],
      "POST /incidents": makeIncident({ id: "inc-7" }),
      "GET /incidents/inc-7": makeIncident({ id: "inc-7" }),
      "GET /incidents/inc-7/timeline": [],
      "GET /incidents/inc-7/comments": [],
      ...productsRoute,
    })
    renderRoute("/incidencias/nueva", { session: authResponse(CUSTOMER_USER) })
    await screen.findByRole("option", { name: "Faltantes" })
    expect(screen.queryByLabelText(/^Cliente/)).not.toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText(/Tipo de incidencia/), "it-1")
    await user.type(screen.getByLabelText(/Título/), "Faltan cajas")
    await user.type(screen.getByLabelText(/Descripción/), "Detalle")
    await user.click(screen.getByRole("button", { name: "Reportar incidencia" }))
    await waitFor(() => expect(api.calls("POST /incidents")).toHaveLength(1))
    expect(api.calls("POST /incidents")[0].body).not.toHaveProperty("customer_id")
  })

  it("sin incidents.create la ruta no está disponible", async () => {
    mockApi({})
    renderRoute("/incidencias/nueva", {
      session: authResponse({ permissions: ["incidents.read"] }),
    })
    expect(await screen.findByRole("heading", { name: "Sin permisos" })).toBeInTheDocument()
  })
})

describe("Tipos de incidencia", () => {
  it("lista los tipos y desactiva uno con confirmación", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /incident-types": [
        makeIncidentType(),
        makeIncidentType({ id: "it-2", code: "LOSS", name: "Pérdida", is_system: false }),
      ],
      "POST /incident-types/it-2/disable": makeIncidentType({ id: "it-2", is_active: false }),
    })
    renderRoute("/incidencias/tipos")
    expect(await screen.findByText("Faltantes")).toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "Desactivar Pérdida" }))
    const dialog = await screen.findByRole("alertdialog")
    await user.click(within(dialog).getByRole("button", { name: "Desactivar" }))
    await waitFor(() => expect(api.calls("POST /incident-types/it-2/disable")).toHaveLength(1))
  })

  it("crea un tipo con código normalizado y muestra el código duplicado", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /incident-types": [makeIncidentType()],
      "POST /incident-types": () => apiError(409, "incident_type_code_already_exists", "dup"),
    })
    renderRoute("/incidencias/tipos")
    await user.click(await screen.findByRole("button", { name: /Nuevo tipo/ }))
    const dialog = await screen.findByRole("dialog")
    await user.type(within(dialog).getByLabelText(/Código/), "mi_tipo")
    await user.type(within(dialog).getByLabelText(/Nombre/), "Mi tipo")
    await user.click(within(dialog).getByRole("button", { name: "Crear tipo" }))
    await waitFor(() => expect(api.calls("POST /incident-types")).toHaveLength(1))
    expect(api.calls("POST /incident-types")[0].body).toMatchObject({
      code: "MI_TIPO",
      name: "Mi tipo",
      default_priority: "NORMAL",
      requires_closure_approval: false,
    })
    expect(
      await within(dialog).findByText("Ya existe un tipo de incidencia con ese código.")
    ).toBeInTheDocument()
  })

  it("sin incidents.configure no se puede entrar", async () => {
    mockApi({ "GET /incident-types": [makeIncidentType()] })
    renderRoute("/incidencias/tipos", {
      session: authResponse({ permissions: ["incidents.read", "incidents.create"] }),
    })
    expect(await screen.findByRole("heading", { name: "Sin permisos" })).toBeInTheDocument()
  })

  it("un usuario de cliente con configure tampoco entra (ruta interna)", async () => {
    mockApi({ "GET /incident-types": [makeIncidentType()] })
    renderRoute("/incidencias/tipos", {
      session: authResponse({
        ...CUSTOMER_USER,
        permissions: ["incidents.read", "incidents.configure"],
      }),
    })
    expect(await screen.findByRole("heading", { name: "Sin permisos" })).toBeInTheDocument()
  })
})

describe("Reportar desde otras operaciones", () => {
  it("arma la URL con la operación relacionada", () => {
    expect(
      reportIncidentUrl({ type: "SHIPMENT", id: "s 1", number: "ENV-000001", customerId: "c-1" })
    ).toBe("/incidencias/nueva?cliente=c-1&tipo=SHIPMENT&id=s+1&numero=ENV-000001")
  })

  it("el detalle del pedido ofrece «Reportar incidencia» con incidents.create", async () => {
    mockApi({
      "GET /orders/o-1": makeOrder(),
      "GET /orders/o-1/history": { items: [] },
      "GET /orders/o-1/dispatch-readiness": {},
    })
    renderRoute("/pedidos/o-1")
    const link = await screen.findByRole("link", { name: /Reportar incidencia/ })
    expect(link.getAttribute("href")).toMatch(/^\/incidencias\/nueva\?/)
    expect(link.getAttribute("href")).toContain("tipo=ORDER")
    expect(link.getAttribute("href")).toContain("id=o-1")
  })

  it("sin incidents.create el pedido no lo ofrece", async () => {
    mockApi({
      "GET /orders/o-1": makeOrder(),
      "GET /orders/o-1/history": { items: [] },
      "GET /orders/o-1/dispatch-readiness": {},
    })
    renderRoute("/pedidos/o-1", { session: authResponse({ permissions: ["orders.read"] }) })
    await screen.findByRole("heading", { name: /PED-/ })
    expect(screen.queryByRole("link", { name: /Reportar incidencia/ })).not.toBeInTheDocument()
  })
})
