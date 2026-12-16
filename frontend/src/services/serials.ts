import { apiClient, toQueryString } from "@/services/api-client"
import type { Page } from "@/types/api"
import type { Serial, SerialCreate, SerialListParams, SerialUpdate } from "@/types/serials"

interface ReadOptions {
  signal?: AbortSignal
}

/** `GET /serials` [products.read]. */
export function listSerials(
  params: SerialListParams = {},
  options: ReadOptions = {}
): Promise<Page<Serial>> {
  const query = toQueryString({
    page: params.page,
    page_size: params.page_size,
    q: params.q?.trim(),
    customer_id: params.customer_id,
    product_id: params.product_id,
    status: params.status,
  })
  return apiClient.get<Page<Serial>>(`/serials${query}`, { signal: options.signal })
}

/** `POST /serials` [lots.manage]. */
export function createSerial(body: SerialCreate): Promise<Serial> {
  return apiClient.post<Serial>("/serials", body)
}

/** `PATCH /serials/{id}` [lots.manage]. */
export function updateSerial(id: string, body: SerialUpdate): Promise<Serial> {
  return apiClient.patch<Serial>(`/serials/${encodeURIComponent(id)}`, body)
}
