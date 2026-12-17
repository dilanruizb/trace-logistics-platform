import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { makeProduct } from "@/test/catalog-fixtures"
import { apiError, mockApi, page } from "@/test/fetch-mock"
import {
  makeIncident,
  makeIncidentComment,
  makeIncidentEvent,
  makeIncidentEvidence,
  makeIncidentType,
  makeSummary,
} from "@/test/incident-fixtures"
import { authResponse, renderRoute } from "@/test/render"

// Huecos de la pantalla de incidencias no cubiertos en incidents.test.tsx: subida de evidencias,
// prioridad, reasignación, línea de tiempo según el rol y filtros del listado.

const CUSTOMER_USER = {
  user_type: "external" as const,
  customer: { id: "c-1", business_name: "Distribuidora Norte S.A." },
  roles: [{ id: 5, name: "CUSTOMER_USER", customer_id: "c-1" }],
  permissions: ["incidents.read", "incidents.create"],
}

function detailRoutes(incident = makeIncident(), extra: Parameters<typeof mockApi>[0] = {}) {
  return {
    [`GET /incidents/${incident.id}`]: incident,
    [`GET /incidents/${incident.id}/timeline`]: [makeIncidentEvent()],
    [`GET /incidents/${incident.id}/comments`]: [makeIncidentComment()],
    ...extra,
  }
}

const file = (name: string, type: string, size = 1024) =>
  new File([new Uint8Array(size)], name, { type })

afterEach(() => {
  vi.restoreAllMocks()
})

describe("Evidencias de la incidencia", () => {
  it("sube una foto y un PDF con su tipo de evidencia", async () => {
    const user = userEvent.setup()
    const api = mockApi(
      detailRoutes(makeIncident(), { "POST /incidents/inc-1/evidences": makeIncidentEvidence() })
    )
    renderRoute("/incidencias/inc-1")
    const input = await screen.findByLabelText("Adjuntar evidencias")
    await user.upload(input, [file("foto.jpg", "image/jpeg"), file("acta.pdf", "application/pdf")])
    const pending = await screen.findByRole("list", { name: "Archivos a adjuntar" })
    expect(pending).toHaveTextContent("foto.jpg")
    expect(pending).toHaveTextContent("acta.pdf")

    await user.click(screen.getByRole("button", { name: "Subir evidencias" }))
    await waitFor(() => expect(api.calls("POST /incidents/inc-1/evidences")).toHaveLength(2))
    const sent = api
      .calls("POST /incidents/inc-1/evidences")
      .map((c) => [(c.form?.get("file") as File).name, c.form?.get("evidence_type")])
    expect(sent).toEqual([
      ["foto.jpg", "PHOTO"],
      ["acta.pdf", "DOCUMENT"],
    ])
  })

  it("rechaza en el cliente un archivo no admitido o demasiado grande, sin llamar a la API", async () => {
    const user = userEvent.setup({ applyAccept: false })
    const api = mockApi(detailRoutes())
    renderRoute("/incidencias/inc-1")
    const input = await screen.findByLabelText("Adjuntar evidencias")

    await user.upload(input, file("virus.exe", "application/octet-stream"))
    expect(await screen.findByRole("alert")).toHaveTextContent("virus.exe")
    expect(screen.queryByRole("button", { name: "Subir evidencias" })).not.toBeInTheDocument()

    await user.upload(input, file("enorme.png", "image/png", 10 * 1024 * 1024 + 1))
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("enorme.png"))
    expect(screen.queryByRole("list", { name: "Archivos a adjuntar" })).not.toBeInTheDocument()
    expect(api.calls("POST /incidents/inc-1/evidences")).toHaveLength(0)
  })

  it("muestra el error del backend al subir y conserva el archivo para reintentar", async () => {
    const user = userEvent.setup()
    mockApi(
      detailRoutes(makeIncident(), {
        "POST /incidents/inc-1/evidences": () =>
          apiError(
            415,
            "unsupported_file_type",
            "El contenido del archivo no corresponde a su tipo."
          ),
      })
    )
    renderRoute("/incidencias/inc-1")
    await user.upload(
      await screen.findByLabelText("Adjuntar evidencias"),
      file("a.png", "image/png")
    )
    await user.click(await screen.findByRole("button", { name: "Subir evidencias" }))

    expect(await screen.findByRole("alert")).toHaveTextContent("a.png")
    expect(screen.getByRole("list", { name: "Archivos a adjuntar" })).toHaveTextContent("a.png")
    expect(screen.getByRole("button", { name: "Subir evidencias" })).toBeEnabled()
  })

  it("una evidencia anulada se marca como tal y no ofrece volver a anularla", async () => {
    mockApi(
      detailRoutes(
        makeIncident({
          evidences: [
            makeIncidentEvidence({
              voided: true,
              voided_at: "2026-12-11T10:00:00Z",
              void_reason: "Foto equivocada",
            }),
          ],
        })
      )
    )
    renderRoute("/incidencias/inc-1")
    const evidences = await screen.findByRole("list", { name: "Evidencias" })
    expect(evidences).toHaveTextContent(/anulada/i)
    expect(evidences).toHaveTextContent("Foto equivocada")
    expect(screen.queryByRole("button", { name: /^Anular / })).not.toBeInTheDocument()
  })

  it("el cliente puede adjuntar en lo propio mientras no esté cerrada", async () => {
    mockApi(detailRoutes(makeIncident({ status: "IN_ANALYSIS" })))
    renderRoute("/incidencias/inc-1", { session: authResponse(CUSTOMER_USER) })
    expect(await screen.findByLabelText("Adjuntar evidencias")).toBeInTheDocument()
  })
})

describe("Acciones de la incidencia", () => {
  it("reasignar usa la acción reassign y envía el nuevo responsable con el comentario", async () => {
    const user = userEvent.setup()
    const api = mockApi(
      detailRoutes(
        makeIncident({
          status: "ASSIGNED",
          assignee: { id: "u-2", full_name: "Sergio Supervisor" },
          available_actions: ["reassign"],
        }),
        {
          "GET /incidents/assignees": {
            items: [
              { id: "u-2", full_name: "Sergio Supervisor" },
              { id: "u-4", full_name: "Dora Despacho" },
            ],
          },
          "POST /incidents/inc-1/assign": makeIncident({ status: "ASSIGNED" }),
        }
      )
    )
    renderRoute("/incidencias/inc-1")
    expect(screen.queryByRole("button", { name: "Asignar" })).not.toBeInTheDocument()
    await user.click(await screen.findByRole("button", { name: "Reasignar" }))
    const dialog = await screen.findByRole("dialog")
    await within(dialog).findByRole("option", { name: "Dora Despacho" })
    await user.selectOptions(within(dialog).getByLabelText(/Responsable/), "u-4")
    await user.type(within(dialog).getByLabelText(/Comentario/), "Se encarga Dora")
    await user.click(within(dialog).getByRole("button", { name: "Asignar" }))
    await waitFor(() => expect(api.calls("POST /incidents/inc-1/assign")).toHaveLength(1))
    expect(api.calls("POST /incidents/inc-1/assign")[0].body).toEqual({
      assignee_id: "u-4",
      comment: "Se encarga Dora",
    })
  })

  it("asignar muestra assignee_not_eligible del backend en el campo", async () => {
    const user = userEvent.setup()
    mockApi(
      detailRoutes(makeIncident({ available_actions: ["assign"] }), {
        "GET /incidents/assignees": { items: [{ id: "u-2", full_name: "Sergio Supervisor" }] },
        "POST /incidents/inc-1/assign": () =>
          apiError(422, "assignee_not_eligible", "El responsable no es elegible"),
      })
    )
    renderRoute("/incidencias/inc-1")
    await user.click(await screen.findByRole("button", { name: "Asignar" }))
    const dialog = await screen.findByRole("dialog")
    await within(dialog).findByRole("option", { name: "Sergio Supervisor" })
    await user.selectOptions(within(dialog).getByLabelText(/Responsable/), "u-2")
    await user.click(within(dialog).getByRole("button", { name: "Asignar" }))
    expect(
      await within(dialog).findByText(/El responsable elegido no puede gestionar incidencias/)
    ).toBeInTheDocument()
  })

  it("cambiar la prioridad exige el motivo y envía prioridad y motivo", async () => {
    const user = userEvent.setup()
    const api = mockApi(
      detailRoutes(makeIncident({ available_actions: ["change_priority"] }), {
        "POST /incidents/inc-1/priority": makeIncident({ priority: "CRITICAL" }),
      })
    )
    renderRoute("/incidencias/inc-1")
    await user.click(await screen.findByRole("button", { name: "Cambiar prioridad" }))
    const dialog = await screen.findByRole("dialog")
    await user.selectOptions(
      within(dialog).getByRole("combobox", { name: /Prioridad/ }),
      "CRITICAL"
    )
    await user.click(within(dialog).getByRole("button", { name: "Cambiar prioridad" }))
    expect(api.calls("POST /incidents/inc-1/priority")).toHaveLength(0)
    expect(await within(dialog).findByText("Ingresá el motivo del cambio.")).toBeInTheDocument()

    await user.type(within(dialog).getByLabelText(/Motivo/), "Cliente estratégico")
    await user.click(within(dialog).getByRole("button", { name: "Cambiar prioridad" }))
    await waitFor(() => expect(api.calls("POST /incidents/inc-1/priority")).toHaveLength(1))
    expect(api.calls("POST /incidents/inc-1/priority")[0].body).toEqual({
      priority: "CRITICAL",
      reason: "Cliente estratégico",
    })
  })

  it("volver a análisis exige un comentario", async () => {
    const user = userEvent.setup()
    const api = mockApi(
      detailRoutes(
        makeIncident({ status: "IN_RESOLUTION", available_actions: ["back_to_analysis"] }),
        { "POST /incidents/inc-1/transition": makeIncident({ status: "IN_ANALYSIS" }) }
      )
    )
    renderRoute("/incidencias/inc-1")
    await user.click(await screen.findByRole("button", { name: "Volver a análisis" }))
    const dialog = await screen.findByRole("dialog")
    await user.click(within(dialog).getByRole("button", { name: "Volver a análisis" }))
    expect(api.calls("POST /incidents/inc-1/transition")).toHaveLength(0)

    await user.type(within(dialog).getByLabelText(/Comentario/), "Falta información")
    await user.click(within(dialog).getByRole("button", { name: "Volver a análisis" }))
    await waitFor(() => expect(api.calls("POST /incidents/inc-1/transition")).toHaveLength(1))
    expect(api.calls("POST /incidents/inc-1/transition")[0].body).toEqual({
      status: "IN_ANALYSIS",
      comment: "Falta información",
    })
  })

  it("cerrar envía las notas opcionales y muestra el error de transición inválida", async () => {
    const user = userEvent.setup()
    mockApi(
      detailRoutes(makeIncident({ status: "RESOLVED", available_actions: ["close"] }), {
        "POST /incidents/inc-1/close": () =>
          apiError(409, "invalid_incident_transition", "La incidencia cambió de estado"),
      })
    )
    renderRoute("/incidencias/inc-1")
    await user.click(await screen.findByRole("button", { name: "Cerrar" }))
    const dialog = await screen.findByRole("dialog")
    await user.click(within(dialog).getByRole("button", { name: "Cerrar incidencia" }))
    expect(
      await within(dialog).findByText(/no puede pasar a ese estado desde su estado actual/)
    ).toBeInTheDocument()
  })

  it("el cliente comenta sin is_internal", async () => {
    const user = userEvent.setup()
    const api = mockApi(
      detailRoutes(makeIncident(), { "POST /incidents/inc-1/comments": makeIncidentComment() })
    )
    renderRoute("/incidencias/inc-1", { session: authResponse(CUSTOMER_USER) })
    await user.type(await screen.findByLabelText(/Nuevo comentario/), "Sigo esperando")
    await user.click(screen.getByRole("button", { name: "Comentar" }))
    await waitFor(() => expect(api.calls("POST /incidents/inc-1/comments")).toHaveLength(1))
    expect(api.calls("POST /incidents/inc-1/comments")[0].body).toEqual({ body: "Sigo esperando" })
  })
})

describe("Línea de tiempo", () => {
  const events = [
    makeIncidentEvent(),
    makeIncidentEvent({
      id: "ev-2",
      event_type: "PRIORITY_CHANGED",
      is_internal: true,
      data: { from_priority: "NORMAL", to_priority: "CRITICAL", reason: "Cliente VIP" },
    }),
    makeIncidentEvent({
      id: "ev-3",
      event_type: "STATUS_CHANGED",
      from_status: "OPEN",
      to_status: "IN_ANALYSIS",
      data: { comment: "Revisando el faltante" },
    }),
  ]

  it("el personal interno ve los eventos internos con su detalle", async () => {
    mockApi(detailRoutes(makeIncident(), { "GET /incidents/inc-1/timeline": events }))
    renderRoute("/incidencias/inc-1")
    const timeline = await screen.findByRole("list", { name: "Línea de tiempo" })
    await waitFor(() => expect(within(timeline).getAllByRole("listitem")).toHaveLength(3))
    expect(timeline).toHaveTextContent("Cambio de prioridad")
    expect(timeline).toHaveTextContent("Normal → Crítica")
    expect(timeline).toHaveTextContent("Cliente VIP")
    expect(timeline).toHaveTextContent("Revisando el faltante")
    expect(within(timeline).getAllByText("Interno")).toHaveLength(1)
  })

  it("el cliente no ve los eventos internos ni su motivo", async () => {
    mockApi(detailRoutes(makeIncident(), { "GET /incidents/inc-1/timeline": events }))
    renderRoute("/incidencias/inc-1", { session: authResponse(CUSTOMER_USER) })
    const timeline = await screen.findByRole("list", { name: "Línea de tiempo" })
    await waitFor(() => expect(within(timeline).getAllByRole("listitem")).toHaveLength(2))
    expect(timeline).not.toHaveTextContent("Cambio de prioridad")
    expect(timeline).not.toHaveTextContent("Cliente VIP")
    expect(timeline).toHaveTextContent("Revisando el faltante")
  })
})

describe("Listado: filtros", () => {
  const listRoutes = (items = [makeIncident()]) => ({
    "GET /incidents": page(items),
    "GET /incidents/summary": makeSummary(),
    "GET /incident-types": [makeIncidentType()],
  })

  it("los filtros de estado, tipo y prioridad viajan a la API", async () => {
    const user = userEvent.setup()
    const api = mockApi(listRoutes())
    renderRoute("/incidencias")
    await screen.findByRole("link", { name: "INC-000001" })
    await user.click(screen.getByRole("tab", { name: "Todas" }))

    await user.selectOptions(screen.getByLabelText("Filtrar por estado"), "IN_ANALYSIS")
    await user.selectOptions(screen.getByLabelText("Filtrar por prioridad"), "CRITICAL")
    await waitFor(() => {
      const last = api.calls("GET /incidents").at(-1)!
      expect(last.search).toContain("status=IN_ANALYSIS")
      expect(last.search).toContain("priority=CRITICAL")
    })
    expect(api.calls("GET /incidents").at(-1)!.search).not.toContain("open_only")
  })

  it("la búsqueda envía q", async () => {
    const user = userEvent.setup()
    const api = mockApi(listRoutes())
    renderRoute("/incidencias")
    await screen.findByRole("link", { name: "INC-000001" })
    await user.type(screen.getByLabelText("Buscar incidencias"), "faltan")
    await waitFor(() =>
      expect(api.calls("GET /incidents").some((c) => c.search.includes("q=faltan"))).toBe(true)
    )
  })

  it("el cliente no ve filtros de cliente ni de depósito", async () => {
    mockApi(listRoutes())
    renderRoute("/incidencias", { session: authResponse(CUSTOMER_USER) })
    await screen.findByRole("link", { name: "INC-000001" })
    expect(screen.queryByLabelText("Filtrar por cliente")).not.toBeInTheDocument()
    expect(screen.queryByLabelText("Filtrar por depósito")).not.toBeInTheDocument()
  })
})

describe("Alta: evidencias", () => {
  it("si una evidencia falla tras el alta, avisa en el detalle sin perder la incidencia", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /incident-types": [makeIncidentType()],
      "GET /customers": page([]),
      "GET /products": page([makeProduct()]),
      "POST /incidents": makeIncident({ id: "inc-7" }),
      "POST /incidents/inc-7/evidences": () =>
        apiError(415, "unsupported_file_type", "Tipo de archivo no admitido"),
      "GET /incidents/inc-7": makeIncident({ id: "inc-7" }),
      "GET /incidents/inc-7/timeline": [],
      "GET /incidents/inc-7/comments": [],
    })
    renderRoute("/incidencias/nueva?cliente=c-1")
    await screen.findByRole("option", { name: "Faltantes" })
    await user.selectOptions(screen.getByLabelText(/Tipo de incidencia/), "it-1")
    await user.type(screen.getByLabelText(/Título/), "Faltan cajas")
    await user.type(screen.getByLabelText(/Descripción/), "Detalle")
    await user.upload(screen.getByLabelText("Adjuntar evidencias"), file("caja.png", "image/png"))
    await user.click(screen.getByRole("button", { name: "Reportar incidencia" }))

    await waitFor(() => expect(api.calls("POST /incidents")).toHaveLength(1))
    expect(
      await screen.findByText("La incidencia se creó, pero algunas evidencias no se subieron")
    ).toBeInTheDocument()
    expect(screen.getByRole("heading", { name: "INC-000001" })).toBeInTheDocument()
    expect(api.calls("POST /incidents/inc-7/evidences")).toHaveLength(1)
  })
})

describe("Tipos de incidencia: edición", () => {
  it("edita un tipo y envía solo los campos modificables (sin código)", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /incident-types": [makeIncidentType()],
      "PATCH /incident-types/it-1": makeIncidentType({ name: "Faltantes (renombrado)" }),
    })
    renderRoute("/incidencias/tipos", {
      session: authResponse({ permissions: ["incidents.read", "incidents.configure"] }),
    })
    await user.click(await screen.findByRole("button", { name: "Editar Faltantes" }))
    const dialog = await screen.findByRole("dialog")
    expect(within(dialog).getByLabelText(/Código/)).toBeDisabled()
    const name = within(dialog).getByLabelText(/Nombre/)
    await user.clear(name)
    await user.type(name, "Faltantes (renombrado)")
    await user.click(within(dialog).getByRole("button", { name: /Guardar/ }))
    await waitFor(() => expect(api.calls("PATCH /incident-types/it-1")).toHaveLength(1))
    const body = api.calls("PATCH /incident-types/it-1")[0].body as Record<string, unknown>
    expect(body).toMatchObject({ name: "Faltantes (renombrado)" })
    expect(body).not.toHaveProperty("code")
    expect(body).not.toHaveProperty("is_system")
  })

  it("muestra incident_type_in_use al desactivar un tipo de sistema en uso", async () => {
    const user = userEvent.setup()
    mockApi({
      "GET /incident-types": [makeIncidentType()],
      "POST /incident-types/it-1/disable": () =>
        apiError(409, "incident_type_in_use", "El tipo tiene incidencias abiertas"),
    })
    renderRoute("/incidencias/tipos", {
      session: authResponse({ permissions: ["incidents.read", "incidents.configure"] }),
    })
    await user.click(await screen.findByRole("button", { name: "Desactivar Faltantes" }))
    const dialog = await screen.findByRole("alertdialog")
    await user.click(within(dialog).getByRole("button", { name: /Desactivar/ }))
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "El tipo es del sistema y tiene incidencias abiertas"
    )
  })
})
