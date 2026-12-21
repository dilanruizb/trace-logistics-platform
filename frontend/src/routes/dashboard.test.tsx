import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import {
  authResponse,
  degradedResponse,
  healthyResponse,
  jsonResponse,
  renderRoute,
} from "@/test/render"
import { PERMISSION_CODES } from "@/types/auth"

// La campana de notificaciones de la cabecera consulta `/notifications/unread-count`; estas pruebas
// verifican el panel con UNA sola petición (`/health`), así que arrancan sin `notifications.read`
// (la campana tiene sus propias pruebas en `features/notifications`).
const session = authResponse({
  permissions: PERMISSION_CODES.filter((code) => code !== "notifications.read"),
})

function getRow(name: string) {
  const list = screen.getByRole("list", { name: "Componentes del sistema" })
  const label = within(list).getByText(name)
  const row = label.closest("li")
  if (!row) throw new Error(`No se encontró la fila ${name}`)
  return within(row)
}

describe("DashboardPage", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("muestra el esqueleto de carga mientras consulta la API", () => {
    vi.spyOn(globalThis, "fetch").mockReturnValue(new Promise<Response>(() => {}))

    renderRoute("/", { session })

    expect(screen.getByRole("heading", { name: "Panel" })).toBeInTheDocument()
    expect(screen.getByLabelText("Cargando estado del sistema")).toBeInTheDocument()
  })

  it("muestra los servicios operativos con una respuesta saludable", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(jsonResponse(healthyResponse))

    renderRoute("/", { session })

    expect(await screen.findByText("Operativa")).toBeInTheDocument()
    expect(getRow("API").getByText("Operativa")).toBeInTheDocument()
    expect(getRow("PostgreSQL").getByText("Operativo")).toBeInTheDocument()
    expect(getRow("MongoDB").getByText("Operativo")).toBeInTheDocument()
    expect(screen.getByText("0.1.0")).toBeInTheDocument()
    expect(screen.queryByText(/Servicio degradado/)).not.toBeInTheDocument()
    expect(fetchMock.mock.calls[0][0]).toBe("/api/v1/health")
  })

  it("muestra el estado degradado cuando el backend responde 503", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(jsonResponse(degradedResponse, 503))

    renderRoute("/", { session })

    expect(await screen.findByText(/Servicio degradado/)).toBeInTheDocument()
    expect(getRow("API").getByText("Degradada")).toBeInTheDocument()
    expect(getRow("PostgreSQL").getByText("Operativo")).toBeInTheDocument()
    expect(getRow("MongoDB").getByText("Sin conexión")).toBeInTheDocument()
  })

  it("muestra un error claro y permite reintentar", async () => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValueOnce(jsonResponse(healthyResponse))

    renderRoute("/", { session })

    const alert = await screen.findByRole("alert")
    expect(within(alert).getByText("No se pudo obtener el estado del sistema.")).toBeInTheDocument()
    expect(within(alert).getByText(/No se pudo establecer conexión/)).toBeInTheDocument()

    await userEvent.click(within(alert).getByRole("button", { name: "Reintentar" }))

    await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument())
    expect(getRow("PostgreSQL").getByText("Operativo")).toBeInTheDocument()
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })

  it("muestra el mensaje del backend cuando responde con un error de la API", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      jsonResponse(
        { error: { code: "internal_error", message: "Error interno del servidor" } },
        500
      )
    )

    renderRoute("/", { session })

    const alert = await screen.findByRole("alert")
    expect(within(alert).getByText(/Error interno del servidor/)).toBeInTheDocument()
    expect(within(alert).getByText(/internal_error/)).toBeInTheDocument()
  })

  it("muestra el menú con Panel, Reportes e Indicadores habilitados", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(jsonResponse(healthyResponse))

    renderRoute("/", { session })

    const nav = screen.getAllByRole("navigation", { name: "Navegación principal" })[0]
    expect(within(nav).getByRole("link", { name: /Panel/ })).toHaveAttribute("href", "/")
    // Reportes ya no es un placeholder: es un enlace real a /reportes.
    expect(within(nav).queryByRole("link", { name: "Reportes (próximamente)" })).toBeNull()
    const reportes = within(nav).getByRole("link", { name: /Reportes/ })
    expect(reportes).toHaveAttribute("href", "/reportes")
    expect(reportes).not.toHaveAttribute("aria-disabled")
    expect(within(nav).getByRole("link", { name: /Indicadores/ })).toHaveAttribute(
      "href",
      "/indicadores"
    )
    // El portal es solo para usuarios de cliente.
    expect(within(nav).queryByRole("link", { name: /Portal/ })).toBeNull()
    expect(within(nav).getByRole("link", { name: /Incidencias/ })).toHaveAttribute(
      "href",
      "/incidencias"
    )
    expect(within(nav).getByRole("link", { name: /Entregas/ })).toHaveAttribute("href", "/entregas")
    expect(within(nav).getByRole("link", { name: /Despachos/ })).toHaveAttribute(
      "href",
      "/despachos"
    )
    expect(within(nav).getByRole("link", { name: /Pedidos/ })).toHaveAttribute("href", "/pedidos")
    await screen.findByText("Operativa")
  })
})
