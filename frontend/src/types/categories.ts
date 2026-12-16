import type { PageParams } from "@/types/api"
import type { AuditFields } from "@/types/common"

/** `GET /categories` (elementos) y `GET /categories/{id}`. `customer_id` null = categoría general. */
export interface Category extends AuditFields {
  id: string
  customer_id: string | null
  customer_name: string | null
  parent_id: string | null
  parent_name: string | null
  name: string
  description: string | null
  /** Ruta completa, p. ej. "Padre / Hija". */
  path: string
  /** 0 = raíz. */
  depth: number
  is_active: boolean
  children_count: number
}

/** Nodo de `GET /categories/tree`. */
export interface CategoryNode extends Category {
  children: CategoryNode[]
}

export type CategoryScope = "all" | "general" | "customer"

/** Filtros de `GET /categories`. */
export interface CategoryListParams extends PageParams {
  q?: string
  customer_id?: string
  scope?: CategoryScope
  parent_id?: string
  root_only?: boolean
  is_active?: boolean
}

/** Filtros de `GET /categories/tree`. */
export interface CategoryTreeParams {
  customer_id?: string
  is_active?: boolean
}

/** Cuerpo de `POST /categories`. `customer_id` null = general (requiere alcance global). */
export interface CategoryCreate {
  name: string
  description?: string | null
  parent_id?: string | null
  customer_id?: string | null
}

/** Cuerpo de `PATCH /categories/{id}` (no cambia el ámbito). */
export interface CategoryUpdate {
  name?: string
  description?: string | null
  parent_id?: string | null
}
