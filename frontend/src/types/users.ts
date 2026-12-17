import type { PageParams } from "@/types/api"
import type { UserType } from "@/types/auth"

/** Elemento de `GET /users`. */
export interface UserSummary {
  id: string
  email: string
  first_name: string
  last_name: string
  full_name: string
  is_active: boolean
  is_verified: boolean
  user_type: UserType
  customer_id: string | null
  /** Razón social del cliente del usuario externo (`null` para internos). */
  customer_name: string | null
  /** Transportista del usuario (solo usuarios transportistas). */
  carrier_id?: string | null
  carrier_name?: string | null
  last_login_at: string | null
  created_at: string
}

/** Asignación de rol dentro de `UserDetail`. */
export interface UserRoleAssignment {
  assignment_id: number
  role_id: number
  role_name: string
  customer_id: string | null
}

/** `GET /users/{id}`. */
export interface UserDetail extends UserSummary {
  roles: UserRoleAssignment[]
}

/** Filtros de `GET /users`. */
export interface UserListParams extends PageParams {
  q?: string
  is_active?: boolean
  customer_id?: string
}
