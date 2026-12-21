import { screen } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"

import { authResponse, renderRoute } from "@/test/render"
import { PERMISSION_CODES } from "@/types/auth"

describe("NotFoundPage", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("muestra la página 404 para rutas inexistentes dentro del layout", () => {
    const fetchMock = vi.spyOn(globalThis, "fetch")

    // Sin `notifications.read` la campana no consulta nada: la 404 no debe pedir datos a la API.
    renderRoute("/ruta/que/no/existe", {
      session: authResponse({
        permissions: PERMISSION_CODES.filter((code) => code !== "notifications.read"),
      }),
    })

    expect(screen.getByRole("heading", { name: "Página no encontrada" })).toBeInTheDocument()
    expect(screen.getByRole("link", { name: "Volver al panel" })).toHaveAttribute("href", "/")
    expect(
      screen.getAllByRole("navigation", { name: "Navegación principal" }).length
    ).toBeGreaterThan(0)
    expect(fetchMock).not.toHaveBeenCalled()
  })
})
