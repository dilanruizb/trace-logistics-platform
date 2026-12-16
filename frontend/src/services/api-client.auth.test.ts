import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { apiClient, ApiError } from "@/services/api-client"
import { getAccessToken, getSessionSnapshot, resetSession, setSession } from "@/services/session"
import {
  apiError,
  clearCsrfCookie,
  CSRF_VALUE,
  mockApi,
  setCsrfCookie,
  type CapturedRequest,
} from "@/test/fetch-mock"
import { authResponse, jsonResponse } from "@/test/render"

/** `GET /users` responde 401 token_expired salvo con el token renovado. */
function protectedEndpoint(validToken: string, code = "token_expired") {
  return (request: CapturedRequest) =>
    request.headers.get("Authorization") === `Bearer ${validToken}`
      ? jsonResponse({ ok: true, token: validToken })
      : apiError(401, code, "vencido")
}

describe("apiClient: renovación de sesión", () => {
  beforeEach(() => {
    resetSession()
    setSession(authResponse({}, "token-viejo"))
    setCsrfCookie()
  })

  afterEach(() => {
    vi.restoreAllMocks()
    clearCsrfCookie()
    resetSession()
  })

  it("ante 401 token_expired renueva con /auth/refresh y reintenta una vez", async () => {
    const api = mockApi({
      "GET /users": protectedEndpoint("token-nuevo"),
      "POST /auth/refresh": () => jsonResponse(authResponse({}, "token-nuevo")),
    })

    await expect(apiClient.get("/users")).resolves.toEqual({ ok: true, token: "token-nuevo" })

    expect(api.requests.map((r) => `${r.method} ${r.path}`)).toEqual([
      "GET /users",
      "POST /auth/refresh",
      "GET /users",
    ])
    const [refresh] = api.calls("POST /auth/refresh")
    expect(refresh.headers.get("X-CSRF-TOKEN")).toBe(CSRF_VALUE)
    expect(refresh.headers.get("Authorization")).toBeNull()
    expect(refresh.credentials).toBe("include")
    expect(getAccessToken()).toBe("token-nuevo")
    expect(getSessionSnapshot().status).toBe("authenticated")
  })

  it("también renueva ante 401 token_revoked", async () => {
    const api = mockApi({
      "GET /users": protectedEndpoint("token-nuevo", "token_revoked"),
      "POST /auth/refresh": () => jsonResponse(authResponse({}, "token-nuevo")),
    })

    await apiClient.get("/users")

    expect(api.calls("POST /auth/refresh")).toHaveLength(1)
  })

  it("comparte un único refresh entre peticiones concurrentes (single-flight)", async () => {
    let releaseRefresh: () => void = () => {}
    const refreshGate = new Promise<void>((resolve) => {
      releaseRefresh = resolve
    })
    const api = mockApi({
      "GET /users": protectedEndpoint("token-nuevo"),
      "GET /customers": protectedEndpoint("token-nuevo"),
      "GET /auth/me": protectedEndpoint("token-nuevo"),
      "POST /auth/refresh": async () => {
        await refreshGate
        return jsonResponse(authResponse({}, "token-nuevo"))
      },
    })

    const pending = Promise.all([
      apiClient.get("/users"),
      apiClient.get("/customers"),
      apiClient.get("/auth/me"),
    ])
    await vi.waitFor(() => expect(api.calls("POST /auth/refresh")).toHaveLength(1))
    releaseRefresh()
    const results = await pending

    expect(results).toHaveLength(3)
    expect(api.calls("POST /auth/refresh")).toHaveLength(1)
    const retried = api.requests.filter(
      (r) => r.path !== "/auth/refresh" && r.headers.get("Authorization") === "Bearer token-nuevo"
    )
    expect(retried).toHaveLength(3)
  })

  it("si el refresh falla cierra la sesión como vencida y propaga el error", async () => {
    mockApi({
      "GET /users": protectedEndpoint("token-nuevo"),
      "POST /auth/refresh": () =>
        apiError(401, "refresh_token_reused", "Se detectó la reutilización"),
    })

    const error = await apiClient.get("/users").catch((e: unknown) => e)

    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 401, code: "refresh_token_reused" })
    expect(getAccessToken()).toBeNull()
    expect(getSessionSnapshot()).toMatchObject({ status: "anonymous", endReason: "expired" })
  })

  it("no reintenta más de una vez si el token renovado también es rechazado", async () => {
    const api = mockApi({
      "GET /users": () => apiError(401, "token_expired", "vencido"),
      "POST /auth/refresh": () => jsonResponse(authResponse({}, "token-nuevo")),
    })

    await expect(apiClient.get("/users")).rejects.toMatchObject({ status: 401 })

    expect(api.calls("GET /users")).toHaveLength(2)
    expect(api.calls("POST /auth/refresh")).toHaveLength(1)
    expect(getSessionSnapshot().status).toBe("anonymous")
  })

  it("un 401 no renovable (p. ej. invalid_token) cierra la sesión sin intentar refresh", async () => {
    const api = mockApi({ "GET /users": () => apiError(401, "invalid_token", "inválido") })

    await expect(apiClient.get("/users")).rejects.toMatchObject({ code: "invalid_token" })

    expect(api.calls("POST /auth/refresh")).toHaveLength(0)
    expect(getSessionSnapshot()).toMatchObject({ status: "anonymous", endReason: "expired" })
  })

  it("un 403 no cierra la sesión ni intenta refresh", async () => {
    const api = mockApi({
      "GET /users": () =>
        apiError(403, "forbidden", "Sin permisos", { required_permissions: ["users.read"] }),
    })

    await expect(apiClient.get("/users")).rejects.toMatchObject({
      status: 403,
      details: { required_permissions: ["users.read"] },
    })

    expect(api.calls("POST /auth/refresh")).toHaveLength(0)
    expect(getAccessToken()).toBe("token-viejo")
  })

  it("las llamadas con auth:false (login) no adjuntan token ni renuevan ante 401", async () => {
    const api = mockApi({
      "POST /auth/login": () => apiError(401, "invalid_credentials", "x"),
    })

    await expect(
      apiClient.post("/auth/login", { email: "a@b.c", password: "x" }, { auth: false })
    ).rejects.toMatchObject({ code: "invalid_credentials" })

    expect(api.requests[0].headers.get("Authorization")).toBeNull()
    expect(api.calls("POST /auth/refresh")).toHaveLength(0)
    expect(getAccessToken()).toBe("token-viejo")
  })

  it("expone Retry-After en ApiError.retryAfterSeconds", async () => {
    mockApi({
      "POST /auth/login": () =>
        jsonResponse({ error: { code: "too_many_attempts", message: "x", details: {} } }, 429, {
          "Retry-After": "42",
        }),
    })

    const error = await apiClient.post("/auth/login", {}, { auth: false }).catch((e: unknown) => e)

    expect(error).toMatchObject({ status: 429, code: "too_many_attempts", retryAfterSeconds: 42 })
  })
})
