import { apiClient } from "@/services/api-client"
import type { HealthResponse } from "@/types/api"

/**
 * Consulta el estado del backend. Un 503 no es un fallo de la consulta: el backend informa
 * así el estado "degraded" con el mismo cuerpo `HealthResponse`.
 */
export function getHealth(options: { signal?: AbortSignal } = {}): Promise<HealthResponse> {
  return apiClient.get<HealthResponse>("/health", {
    signal: options.signal,
    acceptStatuses: [503],
  })
}
