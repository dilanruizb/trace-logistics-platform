import {
  apiClient,
  isApiError,
  refreshAccessToken,
  type RequestOptions,
} from "@/services/api-client"
import {
  clearSession,
  csrfHeaders,
  getSessionSnapshot,
  readCsrfToken,
  setSession,
  updateSessionUser,
} from "@/services/session"
import type { AuthResponse, LoginRequest, Me } from "@/types/auth"

export { refreshAccessToken }

/** `POST /auth/login`. Guarda el access token en memoria; el backend setea las cookies. */
export async function login(credentials: LoginRequest): Promise<AuthResponse> {
  const auth = await apiClient.post<AuthResponse>("/auth/login", credentials, { auth: false })
  setSession(auth)
  return auth
}

/**
 * `POST /auth/logout` (cookie de refresh + CSRF). La sesión local se cierra aunque la llamada
 * falle (p. ej. sin conexión): el usuario siempre puede salir.
 */
export async function logout(): Promise<void> {
  try {
    await apiClient.post<void>("/auth/logout", undefined, { auth: false, headers: csrfHeaders() })
  } catch (error) {
    if (!isApiError(error)) throw error
  } finally {
    clearSession("logout")
  }
}

/** `POST /auth/logout-all` (Bearer): revoca todas las sesiones del usuario y cierra la local. */
export async function logoutAll(): Promise<void> {
  try {
    await apiClient.post<void>("/auth/logout-all")
    // Borra las cookies de esta pestaña; la sesión ya está revocada en el servidor.
    await apiClient
      .post<void>("/auth/logout", undefined, { auth: false, headers: csrfHeaders() })
      .catch(() => undefined)
  } finally {
    clearSession("logout")
  }
}

/** `GET /auth/me`. Actualiza los datos del usuario en la sesión. */
export async function getMe(options: Pick<RequestOptions, "signal"> = {}): Promise<Me> {
  const me = await apiClient.get<Me>("/auth/me", { signal: options.signal })
  updateSessionUser(me)
  return me
}

let restoreInFlight: Promise<void> | null = null

/**
 * Intento silencioso de restaurar la sesión al cargar la app (`POST /auth/refresh`).
 * Sin cookie CSRF no hay sesión que restaurar y se evita la petición. Idempotente: llamadas
 * concurrentes (p. ej. StrictMode) comparten la misma petición.
 */
export function restoreSession(): Promise<void> {
  if (getSessionSnapshot().status !== "restoring") return Promise.resolve()
  if (!restoreInFlight) {
    restoreInFlight = (async () => {
      if (!readCsrfToken()) {
        clearSession(null)
        return
      }
      try {
        await refreshAccessToken()
      } catch {
        clearSession(null)
      }
    })().finally(() => {
      restoreInFlight = null
    })
  }
  return restoreInFlight
}
