import { useQueryClient } from "@tanstack/react-query"
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useSyncExternalStore,
  type ReactNode,
} from "react"

import { AuthContext, type AuthContextValue } from "@/features/auth/auth-context"
import { checkPermissions } from "@/features/auth/permissions"
import * as authService from "@/services/auth"
import { getSessionSnapshot, subscribeSession } from "@/services/session"
import type { LoginRequest } from "@/types/auth"

/**
 * Expone la sesión (en memoria) a la UI e intenta restaurarla en silencio al montar.
 * Al cerrar sesión o cambiar de usuario descarta la caché de TanStack Query para no mostrar
 * datos de otra sesión.
 */
export function AuthProvider({ children }: { children: ReactNode }) {
  const session = useSyncExternalStore(subscribeSession, getSessionSnapshot, getSessionSnapshot)
  const queryClient = useQueryClient()

  useEffect(() => {
    void authService.restoreSession()
  }, [])

  const userId = session.user?.id ?? null
  const previousUserId = useRef(userId)
  useEffect(() => {
    if (previousUserId.current !== null && previousUserId.current !== userId) {
      queryClient.clear()
    }
    previousUserId.current = userId
  }, [userId, queryClient])

  const login = useCallback(async (credentials: LoginRequest) => {
    const auth = await authService.login(credentials)
    return auth.user
  }, [])

  const value = useMemo<AuthContextValue>(() => {
    const permissions: ReadonlySet<string> = new Set(session.user?.permissions ?? [])
    return {
      status: session.status,
      user: session.user,
      permissions,
      endReason: session.endReason,
      isAuthenticated: session.status === "authenticated",
      hasPermission: (requirement, mode) => checkPermissions(permissions, requirement, mode),
      login,
      logout: authService.logout,
      logoutAll: authService.logoutAll,
    }
  }, [session, login])

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
