import { apiClient } from "@/services/api-client"
import type { PermissionItem, Role, RoleCreate } from "@/types/roles"

interface ReadOptions {
  signal?: AbortSignal
}

/** `GET /roles` [roles.read]: roles con sus permisos. */
export function listRoles(options: ReadOptions = {}): Promise<Role[]> {
  return apiClient.get<Role[]>("/roles", { signal: options.signal })
}

/** `GET /permissions` [roles.read]: catálogo de permisos. */
export function listPermissions(options: ReadOptions = {}): Promise<PermissionItem[]> {
  return apiClient.get<PermissionItem[]>("/permissions", { signal: options.signal })
}

/** `POST /roles` [roles.manage]. */
export function createRole(body: RoleCreate): Promise<Role> {
  return apiClient.post<Role>("/roles", body)
}

/** `PUT /roles/{id}/permissions` [roles.manage]: reemplaza los permisos del rol. */
export function setRolePermissions(id: number, permissionCodes: string[]): Promise<Role> {
  return apiClient.put<Role>(`/roles/${id}/permissions`, { permission_codes: permissionCodes })
}
