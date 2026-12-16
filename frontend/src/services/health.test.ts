import { afterEach, describe, expect, it, vi } from "vitest"

import { ApiError } from "@/services/api-client"
import { getHealth } from "@/services/health"
import { degradedResponse, healthyResponse, jsonResponse } from "@/test/render"

describe("getHealth", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("consulta /api/v1/health y devuelve el estado", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(jsonResponse(healthyResponse))

    await expect(getHealth()).resolves.toEqual(healthyResponse)
    expect(fetchMock.mock.calls[0][0]).toBe("/api/v1/health")
  })

  it("devuelve el cuerpo degradado cuando el backend responde 503", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(jsonResponse(degradedResponse, 503))

    await expect(getHealth()).resolves.toEqual(degradedResponse)
  })

  it("lanza ApiError ante otros errores HTTP", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      jsonResponse({ error: { code: "internal_error", message: "Error interno" } }, 500)
    )

    await expect(getHealth()).rejects.toBeInstanceOf(ApiError)
  })

  it("lanza ApiError si el 503 no trae un cuerpo de estado (p. ej. proxy sin backend)", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response("<html>503 Service Unavailable</html>", { status: 503 })
    )

    await expect(getHealth()).rejects.toMatchObject({ status: 503, code: "http_error" })
  })

  it("lanza ApiError si el 503 trae el formato de error del backend", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      jsonResponse({ error: { code: "maintenance", message: "En mantenimiento" } }, 503)
    )

    await expect(getHealth()).rejects.toMatchObject({ status: 503, code: "maintenance" })
  })
})
