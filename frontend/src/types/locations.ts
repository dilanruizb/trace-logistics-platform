import type { PageParams } from "@/types/api"
import type { AuditFields } from "@/types/common"

export const LOCATION_TYPES = [
  "ZONE",
  "AISLE",
  "SHELF",
  "RACK",
  "LEVEL",
  "POSITION",
  "SPECIAL",
] as const
export type LocationType = (typeof LOCATION_TYPES)[number]

export const SPECIAL_PURPOSES = [
  "RECEIVING",
  "INSPECTION",
  "QUARANTINE",
  "DAMAGED",
  "DISPATCH",
  "RETURNS",
] as const
export type SpecialPurpose = (typeof SPECIAL_PURPOSES)[number]

/** `GET /locations` (elementos) y `GET /locations/{id}`. Capacidades como string decimal. */
export interface Location extends AuditFields {
  id: string
  warehouse_id: string
  warehouse_code: string
  parent_id: string | null
  location_type: LocationType
  special_purpose: SpecialPurpose | null
  code: string
  /** Código completo, p. ej. `"DEP1/A/01/03"`. */
  full_code: string
  name: string | null
  is_storable: boolean
  customer_id: string | null
  customer_name: string | null
  max_units: string | null
  max_weight_kg: string | null
  max_volume_m3: string | null
  /** No admite ingresos de mercadería (409 `location_inbound_blocked`). */
  inbound_blocked: boolean
  /** No admite salidas: reservas, egresos ni despachos de transferencias (409 `location_outbound_blocked`). */
  outbound_blocked: boolean
  is_active: boolean
  children_count: number
}

/** Nodo de `GET /warehouses/{id}/locations/tree`. */
export interface LocationNode extends Location {
  children: LocationNode[]
}

/** Filtros de `GET /locations`. */
export interface LocationListParams extends PageParams {
  warehouse_id?: string
  parent_id?: string
  location_type?: LocationType
  special_purpose?: SpecialPurpose
  storable_only?: boolean
  customer_id?: string
  q?: string
  is_active?: boolean
}

/** Cuerpo de `POST /locations`. */
export interface LocationCreate {
  warehouse_id: string
  parent_id?: string | null
  location_type: LocationType
  special_purpose?: SpecialPurpose | null
  code: string
  name?: string | null
  customer_id?: string | null
  max_units?: string | null
  max_weight_kg?: string | null
  max_volume_m3?: string | null
}

/** Cuerpo de `PATCH /locations/{id}`. */
export interface LocationUpdate {
  name?: string | null
  customer_id?: string | null
  max_units?: string | null
  max_weight_kg?: string | null
  max_volume_m3?: string | null
  inbound_blocked?: boolean
  outbound_blocked?: boolean
}

/** Sentido de bloqueo de una ubicación. */
export type LocationBlockDirection = "inbound" | "outbound"
