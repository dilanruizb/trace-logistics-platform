import type { ApiErrorBody } from "@/types/api"

export const API_BASE_URL: string = import.meta.env.VITE_API_URL || "/api/v1"

/** Error normalizado de la API. `status` es 0 cuando no hubo respuesta HTTP. */
export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly details: Record<string, unknown>

  constructor(
    status: number,
    code: string,
    message: string,
    details: Record<string, unknown> = {}
  ) {
    super(message)
    this.name = "ApiError"
    this.status = status
    this.code = code
    this.details = details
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
}

type HttpMethod = "GET" | "POST" | "PUT" | "PATCH" | "DELETE"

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

export async function apiRequest<T>(
  method: HttpMethod,
  path: string,
  options: RequestOptions = {}
): Promise<T> {
  const { body, acceptStatuses = [], headers, ...init } = options
  const requestHeaders = new Headers(headers)
  requestHeaders.set("Accept", "application/json")
  if (body !== undefined) requestHeaders.set("Content-Type", "application/json")

  let response: Response
  try {
    response = await fetch(buildUrl(path), {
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

  if (response.status === 204) return undefined as T

  const text = await response.text()
  const payload = parseJson(text)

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

  if (isApiErrorBody(payload)) {
    const { code, message, details } = payload.error
    throw new ApiError(response.status, code, message, isRecord(details) ? details : {})
  }

  // Estados no-2xx que el endpoint documenta con un cuerpo propio (p. ej. 503 en /health).
  if (acceptStatuses.includes(response.status) && payload !== undefined) {
    return payload as T
  }

  const unavailable = response.status === 502 || response.status === 503 || response.status === 504
  throw new ApiError(
    response.status,
    "http_error",
    unavailable
      ? `El servidor no está disponible en este momento (HTTP ${response.status}).`
      : `El servidor respondió con un error inesperado (HTTP ${response.status}).`
  )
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
