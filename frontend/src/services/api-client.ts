import { clearSession, csrfHeaders, getAccessToken, setSession } from "@/services/session"
import type { ApiErrorBody } from "@/types/api"
import type { AuthResponse } from "@/types/auth"

export const API_BASE_URL: string = import.meta.env.VITE_API_URL || "/api/v1"

/** Error normalizado de la API. `status` es 0 cuando no hubo respuesta HTTP. */
export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly details: Record<string, unknown>
  /** Segundos indicados por la cabecera `Retry-After` (p. ej. en 429), o `null`. */
  readonly retryAfterSeconds: number | null

  constructor(
    status: number,
    code: string,
    message: string,
    details: Record<string, unknown> = {},
    retryAfterSeconds: number | null = null
  ) {
    super(message)
    this.name = "ApiError"
    this.status = status
    this.code = code
    this.details = details
    this.retryAfterSeconds = retryAfterSeconds
  }
}

export function isApiError(error: unknown): error is ApiError {
  return error instanceof ApiError
}

export interface RequestOptions extends Omit<RequestInit, "body" | "method"> {
  /** Cuerpo a serializar como JSON. */
  body?: unknown
  /**
   * Códigos de estado no-2xx cuyo cuerpo JSON se devuelve como respuesta válida en lugar de
   * lanzar `ApiError` (p. ej. 503 en `/health`, que trae el estado degradado).
   */
  acceptStatuses?: readonly number[]
  /**
   * `false` para no adjuntar el access token ni intentar renovar la sesión ante un 401
   * (login, refresh y logout). Por defecto `true`.
   */
  auth?: boolean
}

type HttpMethod = "GET" | "POST" | "PUT" | "PATCH" | "DELETE"

/** Códigos 401 que indican un access token vencido/revocado y justifican un refresh. */
export const REFRESHABLE_ERROR_CODES: ReadonlySet<string> = new Set([
  "token_expired",
  "token_revoked",
])

function buildUrl(path: string): string {
  if (/^https?:\/\//i.test(path)) return path
  return `${API_BASE_URL.replace(/\/+$/, "")}/${path.replace(/^\/+/, "")}`
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value)
}

function isApiErrorBody(value: unknown): value is ApiErrorBody {
  if (!isRecord(value) || !isRecord(value.error)) return false
  return typeof value.error.code === "string" && typeof value.error.message === "string"
}

function parseJson(text: string): unknown {
  if (text.trim() === "") return undefined
  try {
    return JSON.parse(text) as unknown
  } catch {
    return undefined
  }
}

function isAbortError(error: unknown): boolean {
  return error instanceof DOMException && error.name === "AbortError"
}

function parseRetryAfter(response: Response): number | null {
  const raw = response.headers.get("Retry-After")
  if (!raw) return null
  const seconds = Number(raw)
  if (Number.isFinite(seconds) && seconds >= 0) return Math.ceil(seconds)
  const date = Date.parse(raw)
  if (Number.isNaN(date)) return null
  return Math.max(0, Math.ceil((date - Date.now()) / 1000))
}

interface RawResponse {
  response: Response
  text: string
  payload: unknown
}

async function send(
  method: HttpMethod,
  path: string,
  options: RequestOptions,
  token: string | null
): Promise<RawResponse> {
  const { body, headers, ...init } = options
  delete (init as RequestOptions).acceptStatuses
  delete (init as RequestOptions).auth
  const requestHeaders = new Headers(headers)
  requestHeaders.set("Accept", "application/json")
  if (body !== undefined) requestHeaders.set("Content-Type", "application/json")
  if (token) requestHeaders.set("Authorization", `Bearer ${token}`)

  let response: Response
  try {
    response = await fetch(buildUrl(path), {
      // La cookie HttpOnly del refresh token debe viajar en /auth/*.
      credentials: "include",
      ...init,
      method,
      headers: requestHeaders,
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch (error) {
    // Las cancelaciones (TanStack Query, navegación) se propagan tal cual.
    if (isAbortError(error)) throw error
    throw new ApiError(
      0,
      "network_error",
      "No se pudo conectar con el servidor. Verificá tu conexión e intentá nuevamente.",
      { cause: error instanceof Error ? error.message : String(error) }
    )
  }

  if (response.status === 204) return { response, text: "", payload: undefined }
  const text = await response.text()
  return { response, text, payload: parseJson(text) }
}

function buildError({ response, payload }: RawResponse): ApiError {
  const retryAfter = parseRetryAfter(response)
  if (isApiErrorBody(payload)) {
    const { code, message, details } = payload.error
    return new ApiError(
      response.status,
      code,
      message,
      isRecord(details) ? details : {},
      retryAfter
    )
  }
  const unavailable = response.status === 502 || response.status === 503 || response.status === 504
  return new ApiError(
    response.status,
    "http_error",
    unavailable
      ? `El servidor no está disponible en este momento (HTTP ${response.status}).`
      : `El servidor respondió con un error inesperado (HTTP ${response.status}).`,
    {},
    retryAfter
  )
}

function finalize<T>(raw: RawResponse, acceptStatuses: readonly number[]): T {
  const { response, text, payload } = raw
  if (response.status === 204) return undefined as T

  if (response.ok) {
    if (payload === undefined && text.trim() !== "") {
      throw new ApiError(
        response.status,
        "invalid_response",
        "El servidor devolvió una respuesta con formato inválido."
      )
    }
    return payload as T
  }

  // Estados no-2xx que el endpoint documenta con un cuerpo propio (p. ej. 503 en /health).
  if (
    !isApiErrorBody(payload) &&
    acceptStatuses.includes(response.status) &&
    payload !== undefined
  ) {
    return payload as T
  }

  throw buildError(raw)
}

function errorCode(payload: unknown): string | null {
  return isApiErrorBody(payload) ? payload.error.code : null
}

// ---------------------------------------------------------------------------------------------
// Renovación del access token (single-flight)
// ---------------------------------------------------------------------------------------------

let refreshInFlight: Promise<AuthResponse> | null = null

/** Serializa el refresh entre pestañas (Web Locks) para no reusar un refresh token ya rotado. */
async function withRefreshLock<T>(task: () => Promise<T>): Promise<T> {
  const locks = typeof navigator !== "undefined" ? navigator.locks : undefined
  if (!locks?.request) return task()
  return locks.request("trace.auth.refresh", task) as Promise<T>
}

function isAuthResponse(value: unknown): value is AuthResponse {
  return isRecord(value) && typeof value.access_token === "string" && isRecord(value.user)
}

/**
 * `POST /auth/refresh` con la cookie HttpOnly + cabecera CSRF. Todas las llamadas concurrentes
 * comparten la misma petición (single-flight). Si tiene éxito, actualiza la sesión en memoria.
 * No limpia la sesión ante un fallo: eso lo decide quien llama.
 */
export function refreshAccessToken(): Promise<AuthResponse> {
  if (!refreshInFlight) {
    refreshInFlight = withRefreshLock(async () => {
      const auth = await apiRequest<unknown>("POST", "/auth/refresh", {
        auth: false,
        headers: csrfHeaders(),
      })
      if (!isAuthResponse(auth)) {
        throw new ApiError(
          200,
          "invalid_response",
          "El servidor devolvió una respuesta de sesión inválida."
        )
      }
      setSession(auth)
      return auth
    }).finally(() => {
      refreshInFlight = null
    })
  }
  return refreshInFlight
}

/** Un fallo de refresh por 4xx significa que la sesión no es recuperable. */
export function isUnrecoverableSessionError(error: unknown): boolean {
  return isApiError(error) && error.status >= 400 && error.status < 500
}

async function freshTokenAfter(staleToken: string): Promise<string> {
  // Otra petición ya renovó el token mientras esta esperaba: se reusa sin volver a rotar.
  const current = getAccessToken()
  if (current && current !== staleToken) return current
  try {
    const auth = await refreshAccessToken()
    return auth.access_token
  } catch (error) {
    if (isUnrecoverableSessionError(error)) clearSession("expired")
    throw error
  }
}

// ---------------------------------------------------------------------------------------------
// Cliente HTTP
// ---------------------------------------------------------------------------------------------

export async function apiRequest<T>(
  method: HttpMethod,
  path: string,
  options: RequestOptions = {}
): Promise<T> {
  const { acceptStatuses = [], auth = true } = options
  const token = auth ? getAccessToken() : null

  let raw = await send(method, path, options, token)

  if (token && raw.response.status === 401) {
    if (!REFRESHABLE_ERROR_CODES.has(errorCode(raw.payload) ?? "")) {
      // Token inválido por otro motivo (usuario inactivo, firma inválida...): sesión terminada.
      clearSession("expired")
      throw buildError(raw)
    }
    const nextToken = await freshTokenAfter(token)
    raw = await send(method, path, options, nextToken)
    if (raw.response.status === 401) {
      clearSession("expired")
      throw buildError(raw)
    }
  }

  return finalize<T>(raw, acceptStatuses)
}

export const apiClient = {
  get: <T>(path: string, options?: RequestOptions) => apiRequest<T>("GET", path, options),
  post: <T>(path: string, body?: unknown, options?: RequestOptions) =>
    apiRequest<T>("POST", path, { ...options, body }),
  put: <T>(path: string, body?: unknown, options?: RequestOptions) =>
    apiRequest<T>("PUT", path, { ...options, body }),
  patch: <T>(path: string, body?: unknown, options?: RequestOptions) =>
    apiRequest<T>("PATCH", path, { ...options, body }),
  delete: <T>(path: string, options?: RequestOptions) => apiRequest<T>("DELETE", path, options),
}

/** Construye un query string omitiendo valores vacíos (`undefined`, `null`, `""`). */
export function toQueryString(
  params: Record<string, string | number | boolean | null | undefined>
): string {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue
    search.set(key, String(value))
  }
  const query = search.toString()
  return query ? `?${query}` : ""
}
