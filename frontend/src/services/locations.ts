import { apiClient, toQueryString } from "@/services/api-client"
import type { Page } from "@/types/api"
import type {
  Location,
  LocationCreate,
  LocationListParams,
  LocationUpdate,
} from "@/types/locations"

interface ReadOptions {
  signal?: AbortSignal
}

const base = (id: string) => `/locations/${encodeURIComponent(id)}`

/** `GET /locations` [warehouses.read]. */
export function listLocations(
  params: LocationListParams = {},
  options: ReadOptions = {}
): Promise<Page<Location>> {
  const query = toQueryString({
    page: params.page,
    page_size: params.page_size,
    warehouse_id: params.warehouse_id,
    parent_id: params.parent_id,
    location_type: params.location_type,
    special_purpose: params.special_purpose,
    storable_only: params.storable_only,
    customer_id: params.customer_id,
    q: params.q?.trim(),
    is_active: params.is_active,
  })
  return apiClient.get<Page<Location>>(`/locations${query}`, { signal: options.signal })
}

/** `GET /locations/{id}` [warehouses.read]. */
export function getLocation(id: string, options: ReadOptions = {}): Promise<Location> {
  return apiClient.get<Location>(base(id), { signal: options.signal })
}

/** `POST /locations` [warehouses.manage]. */
export function createLocation(body: LocationCreate): Promise<Location> {
  return apiClient.post<Location>("/locations", body)
}

/** `PATCH /locations/{id}` [warehouses.manage]. */
export function updateLocation(id: string, body: LocationUpdate): Promise<Location> {
  return apiClient.patch<Location>(base(id), body)
}

/** `POST /locations/{id}/disable` | `/enable` [warehouses.manage]. */
export function setLocationActive(id: string, active: boolean): Promise<Location> {
  return apiClient.post<Location>(`${base(id)}/${active ? "enable" : "disable"}`)
}
