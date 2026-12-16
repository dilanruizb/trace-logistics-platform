import type { ReactNode } from "react"
import { Navigate, useLocation } from "react-router"

import { useAuth } from "@/features/auth/auth-context"
import type { PermissionMode, PermissionRequirement } from "@/features/auth/permissions"

interface PermissionGateProps {
  /** Permiso o lista de permisos requeridos. */
  permission: PermissionRequirement
  /** `all` (por defecto) exige todos; `any` alcanza con uno. */
  mode?: PermissionMode
  children: ReactNode
}

/**
 * Muestra `children` solo si el usuario tiene el permiso. Es una ayuda visual: el backend
 * vuelve a autorizar cada operación.
 */
export function Can({
  permission,
  mode,
  fallback = null,
  children,
}: PermissionGateProps & { fallback?: ReactNode }) {
  const { hasPermission } = useAuth()
  return hasPermission(permission, mode) ? children : fallback
}

/** Protege una ruta por permiso: sin él redirige a `/403`. */
export function RequirePermission({ permission, mode, children }: PermissionGateProps) {
  const { hasPermission } = useAuth()
  const location = useLocation()

  if (!hasPermission(permission, mode)) {
    return <Navigate to="/403" replace state={{ from: location.pathname }} />
  }
  return children
}
