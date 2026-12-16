import { apiClient, toQueryString } from "@/services/api-client"
import type { Page } from "@/types/api"
import type { LocationNode } from "@/types/locations"
import type {
  Warehouse,
  WarehouseCreate,
  WarehouseListParams,
  WarehouseUpdate,
} from "@/types/warehouses"

interface ReadOptions {
  signal?: AbortSignal
}

const base = (id: string) => `/warehouses/${encodeURIComponent(id)}`

/** `GET /warehouses` [warehouses.read]. */
export function listWarehouses(
  params: WarehouseListParams = {},
  options: ReadOptions = {}
): Promise<Page<Warehouse>> {
  const query = toQueryString({
    page: params.page,
    page_size: params.page_size,
    q: params.q?.trim(),
    is_active: params.is_active,
  })
  return apiClient.get<Page<Warehouse>>(`/warehouses${query}`, { signal: options.signal })
}

/** `GET /warehouses/{id}` [warehouses.read]. */
export function getWarehouse(id: string, options: ReadOptions = {}): Promise<Warehouse> {
  return apiClient.get<Warehouse>(base(id), { signal: options.signal })
}

/** `GET /warehouses/{id}/locations/tree` [warehouses.read]. */
export function getLocationTree(id: string, options: ReadOptions = {}): Promise<LocationNode[]> {
  return apiClient.get<LocationNode[]>(`${base(id)}/locations/tree`, { signal: options.signal })
}

/** `POST /warehouses` [warehouses.manage]. */
export function createWarehouse(body: WarehouseCreate): Promise<Warehouse> {
  return apiClient.post<Warehouse>("/warehouses", body)
}

/** `PATCH /warehouses/{id}` [warehouses.manage] (el código no cambia). */
export function updateWarehouse(id: string, body: WarehouseUpdate): Promise<Warehouse> {
  return apiClient.patch<Warehouse>(base(id), body)
}

/** `POST /warehouses/{id}/disable` | `/enable` [warehouses.manage]. */
export function setWarehouseActive(id: string, active: boolean): Promise<Warehouse> {
  return apiClient.post<Warehouse>(`${base(id)}/${active ? "enable" : "disable"}`)
}
