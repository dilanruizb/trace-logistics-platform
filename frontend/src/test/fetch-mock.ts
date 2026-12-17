import { vi } from "vitest"

import { healthyResponse, jsonResponse } from "@/test/render"
import type { AuthResponse } from "@/types/auth"

/** Petición capturada por el mock de `fetch`. */
export interface CapturedRequest {
  method: string
  /** Ruta relativa a `/api/v1`, sin query string (p. ej. `/auth/login`). */
  path: string
  /** Query string original (incluye `?`), o `""`. */
  search: string
  headers: Headers
  body: unknown
  /** Cuerpo multipart (`FormData`), si la petición lo envió. */
  form: FormData | undefined
  credentials: RequestCredentials | undefined
}

export type MockHandler = (request: CapturedRequest) => Response | Promise<Response>

/** Respuestas por `"<MÉTODO> <ruta>"`, p. ej. `"POST /auth/login"`. Un valor no-función se envía como JSON 200. */
export type MockRoutes = Record<string, MockHandler | object>

export function apiError(status: number, code: string, message = code, details = {}) {
  return jsonResponse({ error: { code, message, details } }, status)
}

/**
 * Reemplaza `fetch` por un router en memoria. `GET /health` responde "ok" por defecto; las rutas
 * no declaradas responden 404 con el formato de error de la API. Devuelve las peticiones recibidas.
 */
export function mockApi(routes: MockRoutes = {}) {
  const requests: CapturedRequest[] = []
  const table: MockRoutes = { "GET /health": healthyResponse, ...routes }

  const spy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = new URL(String(input), "http://localhost")
    const path = url.pathname.replace(/^\/api\/v1/, "")
    const method = (init?.method ?? "GET").toUpperCase()
    const rawBody = init?.body
    const request: CapturedRequest = {
      method,
      path,
      search: url.search,
      headers: new Headers(init?.headers),
      body: typeof rawBody === "string" ? (JSON.parse(rawBody) as unknown) : undefined,
      form: rawBody instanceof FormData ? rawBody : undefined,
      credentials: init?.credentials,
    }
    requests.push(request)

    const handler = table[`${method} ${path}`]
    if (handler === undefined) return apiError(404, "not_found", `Sin mock para ${method} ${path}`)
    if (typeof handler === "function") return (handler as MockHandler)(request)
    return jsonResponse(handler)
  })

  return {
    spy,
    requests,
    /** Peticiones a una ruta (`"POST /auth/refresh"`). */
    calls: (key: string) => requests.filter((r) => `${r.method} ${r.path}` === key),
  }
}

export const CSRF_VALUE = "csrf-de-prueba"

/** Simula la cookie CSRF (legible por JS) que deja el backend tras el login. */
export function setCsrfCookie(value = CSRF_VALUE) {
  document.cookie = `trace_csrf_refresh=${value}; path=/`
}

export function clearCsrfCookie() {
  document.cookie = "trace_csrf_refresh=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/"
}

/** `Page<T>` con una sola página. */
export function page<T>(items: T[]) {
  return { items, page: 1, page_size: 20, total: items.length, pages: items.length ? 1 : 0 }
}

/** Handler que devuelve un `AuthResponse` como JSON. */
export function respondAuth(auth: AuthResponse): MockHandler {
  return () => jsonResponse(auth)
}
