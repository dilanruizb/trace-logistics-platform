import type { PageParams } from "@/types/api"

/** `GET /customers` (elementos) y `GET /customers/{id}`. */
export interface Customer {
  id: string
  business_name: string
  tax_identifier: string
  email: string | null
  phone: string | null
  address: string | null
  is_active: boolean
  created_at: string
  updated_at: string
}

/** Filtros de `GET /customers`. */
export interface CustomerListParams extends PageParams {
  q?: string
  is_active?: boolean
}
