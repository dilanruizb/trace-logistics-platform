import { createContext, useContext } from "react"

import type { PermissionMode, PermissionRequirement } from "@/features/auth/permissions"
import type { SessionEndReason, SessionStatus } from "@/services/session"
import type { LoginRequest, Me } from "@/types/auth"

export interface AuthContextValue {
  /** `restoring` mientras se intenta recuperar la sesión al cargar la app. */
  status: SessionStatus
  user: Me | null
  /** Permisos efectivos del usuario (con al menos un alcance). */
  permissions: ReadonlySet<string>
  endReason: SessionEndReason
  isAuthenticated: boolean
  hasPermission: (requirement: PermissionRequirement, mode?: PermissionMode) => boolean
  login: (credentials: LoginRequest) => Promise<Me>
  logout: () => Promise<void>
  logoutAll: () => Promise<void>
}

export const AuthContext = createContext<AuthContextValue | null>(null)

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext)
  if (!context) throw new Error("useAuth debe usarse dentro de <AuthProvider>")
  return context
}
