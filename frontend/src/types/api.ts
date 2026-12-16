/**
 * Contratos compartidos con la API de TRACE (`/api/v1`).
 */

/** Formato único de error del backend: `{"error": {"code", "message", "details"}}`. */
export interface ApiErrorBody {
  error: {
    code: string
    message: string
    details?: Record<string, unknown>
  }
}

export type ServiceStatus = "up" | "down"

/** Respuesta de `GET /api/v1/health`. El backend responde 503 con este mismo cuerpo cuando está degradado. */
export interface HealthResponse {
  status: "ok" | "degraded"
  version: string
  services: {
    postgres: ServiceStatus
    mongodb: ServiceStatus
  }
}
