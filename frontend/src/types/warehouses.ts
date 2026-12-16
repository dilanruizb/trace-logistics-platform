import type { PageParams } from "@/types/api"
import type { AuditFields } from "@/types/common"

/** Configuración del depósito (`settings`). */
export interface WarehouseSettings {
  default_receiving_location_id: string | null
  notes: string | null
}

/** `GET /warehouses` (elementos) y `GET /warehouses/{id}`. */
export interface Warehouse extends AuditFields {
  id: string
  code: string
  name: string
  address: string | null
  city: string | null
  province: string | null
  country_code: string
  is_active: boolean
  settings: WarehouseSettings
  locations_count: number
}

/** Filtros de `GET /warehouses`. */
export interface WarehouseListParams extends PageParams {
  q?: string
  is_active?: boolean
}

/** Cuerpo de `POST /warehouses`. */
export interface WarehouseCreate {
  code: string
  name: string
  address?: string | null
  city?: string | null
  province?: string | null
  country_code?: string
  settings?: Partial<WarehouseSettings>
}

/** Cuerpo de `PATCH /warehouses/{id}` (el código no cambia). */
export type WarehouseUpdate = Partial<Omit<WarehouseCreate, "code">>
