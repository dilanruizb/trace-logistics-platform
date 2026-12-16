import { isApiError } from "@/services/api-client"

/** Mensaje comprensible para mostrar un error de la API en un estado de error. */
export function describeApiError(error: unknown): string {
  if (isApiError(error)) {
    if (error.code === "network_error") {
      return "No se pudo establecer conexión con el servidor de TRACE. Verificá tu conexión e intentá nuevamente."
    }
    if (error.status === 403) {
      return "No tenés permisos para ver esta información."
    }
    if (error.code === "http_error" || error.code === "invalid_response") return error.message
    return `${error.message} (código: ${error.code})`
  }
  return "Ocurrió un error inesperado al consultar el servidor."
}
