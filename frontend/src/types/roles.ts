/** Elemento de `GET /roles` (`RoleSchema`). */
export interface Role {
  id: number
  name: string
  description: string | null
  is_system_role: boolean
  is_active: boolean
  /** Códigos de permiso, ordenados. */
  permissions: string[]
}

/** Elemento de `GET /permissions`. */
export interface PermissionItem {
  id: number
  code: string
  description: string
}

/** Cuerpo de `POST /roles` (`RoleCreateSchema`). */
export interface RoleCreate {
  name: string
  description: string | null
  permission_codes: string[]
}
