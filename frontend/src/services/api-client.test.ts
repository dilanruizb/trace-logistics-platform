import { afterEach, describe, expect, it, vi } from "vitest"

import { ApiError, apiClient } from "@/services/api-client"
import { jsonResponse } from "@/test/render"

describe("apiClient", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("antepone la URL base /api/v1 y devuelve el JSON de una respuesta exitosa", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(jsonResponse({ id: 1 }))

    await expect(apiClient.get<{ id: number }>("/customers/1")).resolves.toEqual({ id: 1 })

    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe("/api/v1/customers/1")
    expect(init?.method).toBe("GET")
    expect(new Headers(init?.headers).get("Accept")).toBe("application/json")
  })

  it("serializa el cuerpo como JSON en POST", async () => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValue(jsonResponse({ ok: true }, 201))

    await apiClient.post("/customers", { name: "ACME" })

    const [, init] = fetchMock.mock.calls[0]
    expect(init?.method).toBe("POST")
    expect(init?.body).toBe(JSON.stringify({ name: "ACME" }))
    expect(new Headers(init?.headers).get("Content-Type")).toBe("application/json")
  })

  it("convierte el formato de error del backend en ApiError", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      jsonResponse(
        {
          error: {
            code: "validation_error",
            message: "Datos inválidos",
            details: { name: ["Campo obligatorio"] },
          },
        },
        422
      )
    )

    const error = await apiClient.post("/customers", {}).catch((e: unknown) => e)

    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({
      status: 422,
      code: "validation_error",
      message: "Datos inválidos",
      details: { name: ["Campo obligatorio"] },
    })
  })

  it("usa details vacío cuando el backend no lo envía", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      jsonResponse({ error: { code: "not_found", message: "No existe" } }, 404)
    )

    const error = await apiClient.get("/customers/99").catch((e: unknown) => e)

    expect(error).toMatchObject({ status: 404, code: "not_found", details: {} })
  })

  it("devuelve http_error cuando la respuesta de error no tiene el formato esperado", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response("<html>Bad Gateway</html>", { status: 502 })
    )

    const error = await apiClient.get("/health").catch((e: unknown) => e)

    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 502, code: "http_error" })
  })

  it("convierte un fallo de red en ApiError con código network_error", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("Failed to fetch"))

    const error = await apiClient.get("/health").catch((e: unknown) => e)

    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 0, code: "network_error" })
  })

  it("propaga las cancelaciones sin convertirlas en network_error", async () => {
    const abortError = new DOMException("Aborted", "AbortError")
    vi.spyOn(globalThis, "fetch").mockRejectedValue(abortError)

    await expect(apiClient.get("/health")).rejects.toBe(abortError)
  })

  it("devuelve undefined en respuestas 204", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(null, { status: 204 }))

    await expect(apiClient.delete("/customers/1")).resolves.toBeUndefined()
  })
})
