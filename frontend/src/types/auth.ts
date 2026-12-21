/**
 * Contratos de autenticación y autorización (`/api/v1/auth`, `/roles`, `/permissions`).
 * Formas exactas del contrato de la Etapa 2 (snake_case).
 */

/** Catálogo de permisos conocido por el frontend. El backend puede agregar otros. */
export const PERMISSION_CODES = [
  "users.read",
  "users.create",
  "users.update",
  "users.disable",
  "roles.read",
  "roles.manage",
  "roles.assign",
  "customers.read",
  "customers.create",
  "customers.update",
  "customers.disable",
  "products.read",
  "products.create",
  "products.update",
  "products.disable",
  "products.transfer_owner",
  "categories.manage",
  "identifiers.manage",
  "lots.manage",
  "lots.release",
  "warehouses.read",
  "warehouses.manage",
  "inventory.read",
  "inventory.move",
  "inventory.adjust",
  "inventory.reserve",
  "receipts.read",
  "receipts.create",
  "discrepancies.resolve",
  "orders.create",
  "requests.read",
  "approvals.decide",
  "approvals.manage",
  "orders.read",
  "orders.manage",
  "picking.read",
  "picking.manage",
  "picking.execute",
  "shipments.read",
  "shipments.manage",
  "shipments.track",
  "carriers.read",
  "carriers.manage",
  "deliveries.read",
  "deliveries.record",
  "deliveries.manage",
  "incidents.read",
  "incidents.create",
  "incidents.manage",
  "incidents.approve_closure",
  "incidents.reopen",
  "incidents.configure",
  "reports.read",
  "reports.export",
  "audit.read",
  "audit.verify",
  "traceability.read",
  "notifications.read",
  "integrations.manage",
] as const

export type PermissionCode = (typeof PERMISSION_CODES)[number]

/** Usuario interno (operador logístico) o externo (usuario de un cliente comercial). */
export type UserType = "internal" | "external"

export interface CustomerRef {
  id: string
  business_name: string
}

export interface CarrierRef {
  id: string
  name: string
}

/** Rol asignado al usuario autenticado. `customer_id` null = alcance global. */
export interface MeRole {
  id: number
  name: string
  customer_id: string | null
}

/** Respuesta de `GET /auth/me` (y `user` dentro de `AuthResponse`). */
export interface Me {
  id: string
  email: string
  first_name: string
  last_name: string
  full_name: string
  is_active: boolean
  is_verified: boolean
  user_type: UserType
  customer: CustomerRef | null
  /**
   * Transportista del usuario (solo usuarios transportistas). El contrato de la Etapa 6 no
   * define este campo en `/auth/me`: si falta, se reconoce al usuario por el rol `CARRIER`.
   */
  carrier?: CarrierRef | null
  roles: MeRole[]
  /** Códigos de permiso con al menos un alcance, ordenados. */
  permissions: string[]
}

/** Respuesta de `POST /auth/login` y `POST /auth/refresh`. */
export interface AuthResponse {
  access_token: string
  token_type: "Bearer"
  /** Vigencia del access token, en segundos. */
  expires_in: number
  user: Me
}

/** Cuerpo de `POST /auth/login`. */
export interface LoginRequest {
  email: string
  password: string
}

/** `GET /roles`. */
export interface Role {
  id: number
  name: string
  description: string | null
  is_system_role: boolean
  is_active: boolean
  permissions: string[]
}

/** `GET /permissions`. */
export interface Permission {
  id: number
  code: string
  description: string
}
