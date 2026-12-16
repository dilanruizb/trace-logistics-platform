import { apiClient, toQueryString } from "@/services/api-client"
import type { Page } from "@/types/api"
import type { Lot, LotCreate, LotListParams, LotUpdate } from "@/types/lots"

interface ReadOptions {
  signal?: AbortSignal
}

/** `GET /lots` [products.read]. */
export function listLots(
  params: LotListParams = {},
  options: ReadOptions = {}
): Promise<Page<Lot>> {
  const query = toQueryString({
    page: params.page,
    page_size: params.page_size,
    q: params.q?.trim(),
    customer_id: params.customer_id,
    product_id: params.product_id,
    status: params.status,
    expired: params.expired,
    expires_before: params.expires_before,
  })
  return apiClient.get<Page<Lot>>(`/lots${query}`, { signal: options.signal })
}

/** `POST /lots` [lots.manage]. */
export function createLot(body: LotCreate): Promise<Lot> {
  return apiClient.post<Lot>("/lots", body)
}

/** `PATCH /lots/{id}` [lots.manage]. */
export function updateLot(id: string, body: LotUpdate): Promise<Lot> {
  return apiClient.patch<Lot>(`/lots/${encodeURIComponent(id)}`, body)
}
