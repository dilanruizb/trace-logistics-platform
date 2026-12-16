import { isApiError } from "@/services/api-client"

export interface LoginErrorView {
  title: string
  description: string
}

function formatWait(seconds: number | null): string {
  if (seconds === null || seconds <= 0) return "unos minutos"
  if (seconds < 60) return seconds === 1 ? "1 segundo" : `${seconds} segundos`
  const minutes = Math.ceil(seconds / 60)
  return minutes === 1 ? "1 minuto" : `${minutes} minutos`
}

/** Traduce un error del login a un mensaje claro para el usuario. */
export function describeLoginError(error: unknown): LoginErrorView {
  if (!isApiError(error)) {
    return {
      title: "No se pudo iniciar sesión",
      description: "Ocurrió un error inesperado. Intentá nuevamente.",
    }
  }

  switch (error.code) {
    case "invalid_credentials":
      return {
        title: "Credenciales incorrectas",
        description: "El email o la contraseña no son válidos. Revisalos e intentá nuevamente.",
      }
    case "too_many_attempts":
      return {
        title: "Demasiados intentos",
        description: `Por seguridad bloqueamos temporalmente el ingreso. Esperá ${formatWait(
          error.retryAfterSeconds
        )} antes de volver a intentar.`,
      }
    case "network_error":
      return {
        title: "Sin conexión con el servidor",
        description:
          "No se pudo conectar con TRACE. Verificá tu conexión a internet e intentá nuevamente.",
      }
  }

  if (error.status >= 500 || error.code === "http_error") {
    return {
      title: "Servicio no disponible",
      description:
        "El servidor no pudo procesar el ingreso en este momento. Intentá nuevamente en unos minutos.",
    }
  }

  return { title: "No se pudo iniciar sesión", description: error.message }
}

/** Errores de validación por campo devueltos por el backend (`details.{email,password}`). */
export function loginFieldErrors(error: unknown): Partial<Record<"email" | "password", string>> {
  if (!isApiError(error) || error.status !== 422) return {}
  const result: Partial<Record<"email" | "password", string>> = {}
  for (const field of ["email", "password"] as const) {
    const value = error.details[field]
    const message = Array.isArray(value) ? value.find((item) => typeof item === "string") : value
    if (typeof message === "string" && message) result[field] = message
  }
  return result
}
