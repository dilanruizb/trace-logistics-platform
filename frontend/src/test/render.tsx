import { QueryClient } from "@tanstack/react-query"
import { render } from "@testing-library/react"
import { createMemoryRouter, RouterProvider, type InitialEntry } from "react-router"

import { AppProviders } from "@/app/providers"
import { routes } from "@/app/router"
import { resetSession, setSession } from "@/services/session"
import type { HealthResponse } from "@/types/api"
import { PERMISSION_CODES, type AuthResponse, type Me } from "@/types/auth"

/** Usuario interno con todos los permisos (equivalente a SUPER_ADMIN). */
export const testUser: Me = {
  id: "00000000-0000-4000-8000-000000000001",
  email: "admin@trace.local",
  first_name: "Ana",
  last_name: "Admin",
  full_name: "Ana Admin",
  is_active: true,
  is_verified: true,
  user_type: "internal",
  customer: null,
  roles: [{ id: 1, name: "SUPER_ADMIN", customer_id: null }],
  permissions: [...PERMISSION_CODES].sort(),
}

/** Construye un `AuthResponse` de prueba, con el usuario opcionalmente modificado. */
export function authResponse(
  user: Partial<Me> = {},
  accessToken = "test-access-token"
): AuthResponse {
  return {
    access_token: accessToken,
    token_type: "Bearer",
    expires_in: 900,
    user: { ...testUser, ...user },
  }
}

export interface RenderRouteOptions {
  /**
   * Sesión con la que arranca la app. Por defecto, `authResponse()` (usuario con todos los
   * permisos, sin pedir nada a la API). `null` = sin sesión en memoria: la app intenta restaurarla
   * con `/auth/refresh` (solo si existe la cookie CSRF) y si no, queda anónima.
   */
  session?: AuthResponse | null
  /** Estado de navegación inicial (p. ej. `{ from: "/usuarios" }` para `/login`). */
  state?: unknown
}

/** Renderiza la app completa (layout + rutas) en memoria, sin reintentos de TanStack Query. */
export function renderRoute(path: string, options: RenderRouteOptions = {}) {
  const { session = authResponse(), state } = options
  resetSession()
  if (session) setSession(session)

  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: Infinity } },
  })
  const url = new URL(path, "http://localhost")
  const entry: InitialEntry =
    state === undefined
      ? path
      : { pathname: url.pathname, search: url.search, hash: url.hash, state }
  const router = createMemoryRouter(routes, { initialEntries: [entry] })

  return {
    router,
    queryClient,
    ...render(
      <AppProviders queryClient={queryClient}>
        <RouterProvider router={router} />
      </AppProviders>
    ),
  }
}

export function jsonResponse(
  body: unknown,
  status = 200,
  headers: Record<string, string> = {}
): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  })
}

export const healthyResponse: HealthResponse = {
  status: "ok",
  version: "0.1.0",
  services: { postgres: "up", mongodb: "up" },
}

export const degradedResponse: HealthResponse = {
  status: "degraded",
  version: "0.1.0",
  services: { postgres: "up", mongodb: "down" },
}
