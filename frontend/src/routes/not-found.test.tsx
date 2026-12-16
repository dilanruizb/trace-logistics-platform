import { screen } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"

import { renderRoute } from "@/test/render"

describe("NotFoundPage", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("muestra la página 404 para rutas inexistentes dentro del layout", () => {
    const fetchMock = vi.spyOn(globalThis, "fetch")

    renderRoute("/ruta/que/no/existe")

    expect(screen.getByRole("heading", { name: "Página no encontrada" })).toBeInTheDocument()
    expect(screen.getByRole("link", { name: "Volver al panel" })).toHaveAttribute("href", "/")
    expect(
      screen.getAllByRole("navigation", { name: "Navegación principal" }).length
    ).toBeGreaterThan(0)
    expect(fetchMock).not.toHaveBeenCalled()
  })
})
