import type { AuthResponse, Me } from "@/types/auth"

/**
 * Estado de sesión del navegador.
 *
 * El access token vive **solo en memoria** (esta variable de módulo): nunca se guarda en
 * localStorage/sessionStorage ni en cookies accesibles desde JS. Al recargar la página se pierde y
 * la sesión se restaura con `POST /auth/refresh`, que usa la cookie HttpOnly del refresh token.
 */

export type SessionStatus = "restoring" | "authenticated" | "anonymous"

/** Motivo del último cierre de sesión: explícito (`logout`) o por vencimiento/revocación (`expired`). */
export type SessionEndReason = "logout" | "expired" | null

export interface SessionSnapshot {
  status: SessionStatus
  user: Me | null
  endReason: SessionEndReason
}

/** Cookie (legible por JS) con el token CSRF del refresh; se envía en `X-CSRF-TOKEN`. */
export const CSRF_COOKIE_NAME = "trace_csrf_refresh"
export const CSRF_HEADER_NAME = "X-CSRF-TOKEN"

const INITIAL_SNAPSHOT: SessionSnapshot = { status: "restoring", user: null, endReason: null }

let accessToken: string | null = null
let snapshot: SessionSnapshot = INITIAL_SNAPSHOT
const listeners = new Set<() => void>()

function emit(next: SessionSnapshot) {
  snapshot = next
  for (const listener of listeners) listener()
}

export function getAccessToken(): string | null {
  return accessToken
}

export function getSessionSnapshot(): SessionSnapshot {
  return snapshot
}

export function subscribeSession(listener: () => void): () => void {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

/** Guarda el resultado de un login/refresh exitoso. */
export function setSession(auth: AuthResponse): void {
  accessToken = auth.access_token
  emit({ status: "authenticated", user: auth.user, endReason: null })
}

/** Actualiza los datos del usuario autenticado (p. ej. tras `GET /auth/me`). */
export function updateSessionUser(user: Me): void {
  if (snapshot.status !== "authenticated") return
  emit({ ...snapshot, user })
}

/** Descarta el access token y deja la sesión como anónima. */
export function clearSession(reason: SessionEndReason = null): void {
  accessToken = null
  if (snapshot.status === "anonymous" && snapshot.endReason === reason) return
  emit({ status: "anonymous", user: null, endReason: reason })
}

/** Vuelve al estado inicial ("restaurando"). Pensado para pruebas. */
export function resetSession(): void {
  accessToken = null
  emit(INITIAL_SNAPSHOT)
}

/** Lee el token CSRF del refresh desde su cookie, o `null` si no existe. */
export function readCsrfToken(): string | null {
  if (typeof document === "undefined") return null
  for (const part of document.cookie.split(";")) {
    const separator = part.indexOf("=")
    if (separator === -1) continue
    const name = part.slice(0, separator).trim()
    if (name !== CSRF_COOKIE_NAME) continue
    const value = part.slice(separator + 1).trim()
    if (!value) return null
    try {
      return decodeURIComponent(value)
    } catch {
      return value
    }
  }
  return null
}

/** Cabeceras CSRF para `/auth/refresh` y `/auth/logout` (vacías si no hay cookie). */
export function csrfHeaders(): Record<string, string> {
  const token = readCsrfToken()
  return token ? { [CSRF_HEADER_NAME]: token } : {}
}
