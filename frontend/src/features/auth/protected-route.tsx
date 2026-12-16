import type { ReactNode } from "react"
import { Navigate, useLocation } from "react-router"

import { useAuth } from "@/features/auth/auth-context"
import { SessionLoader } from "@/features/auth/session-loader"

/** Estado de navegación que recibe `/login` para volver a la página original. */
export interface LoginLocationState {
  from?: string
}

/**
 * Exige sesión iniciada. Mientras se restaura muestra una pantalla de carga; sin sesión redirige
 * a `/login` guardando la ubicación actual en `state.from` (salvo tras un cierre explícito).
 */
export function ProtectedRoute({ children }: { children: ReactNode }) {
  const { status, endReason } = useAuth()
  const location = useLocation()

  if (status === "restoring") return <SessionLoader />

  if (status !== "authenticated") {
    const state: LoginLocationState | undefined =
      endReason === "logout"
        ? undefined
        : { from: `${location.pathname}${location.search}${location.hash}` }
    return <Navigate to="/login" replace state={state} />
  }

  return children
}
