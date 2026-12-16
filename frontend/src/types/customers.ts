import type { PageParams } from "@/types/api"
import type { AuditFields } from "@/types/common"

/** `GET /customers` (elementos) y `GET /customers/{id}` (contrato de la Etapa 3). */
export interface Customer extends AuditFields {
  id: string
  business_name: string
  trade_name: string | null
  tax_identifier: string
  email: string | null
  phone: string | null
  address: string | null
  city: string | null
  province: string | null
  /** ISO 3166-1 alfa-2 (por defecto "AR"). */
  country_code: string
  notes: string | null
  is_active: boolean
}

/** Filtros de `GET /customers`. `q` busca en razón social, nombre comercial y CUIT. */
export interface CustomerListParams extends PageParams {
  q?: string
  is_active?: boolean
}

/** Cuerpo de `POST /customers`. */
export interface CustomerCreate {
  business_name: string
  tax_identifier: string
  trade_name?: string | null
  email?: string | null
  phone?: string | null
  address?: string | null
  city?: string | null
  province?: string | null
  country_code?: string
  notes?: string | null
}

/** Cuerpo de `PATCH /customers/{id}` (todo menos `tax_identifier`). */
export type CustomerUpdate = Partial<Omit<CustomerCreate, "tax_identifier">>

/** `GET /customers/{id}/contacts`. */
export interface CustomerContact extends AuditFields {
  id: string
  customer_id: string
  full_name: string
  position: string | null
  email: string | null
  phone: string | null
  is_primary: boolean
  is_active: boolean
  notes: string | null
}

/** Cuerpo de `POST /customers/{id}/contacts`. */
export interface CustomerContactCreate {
  full_name: string
  position?: string | null
  email?: string | null
  phone?: string | null
  is_primary?: boolean
  notes?: string | null
}

/** Cuerpo de `PATCH /customers/{id}/contacts/{contact_id}`. */
export type CustomerContactUpdate = Partial<CustomerContactCreate> & { is_active?: boolean }
