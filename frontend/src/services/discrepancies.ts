import { apiClient, toQueryString } from "@/services/api-client"
import type { Page } from "@/types/api"
import type { Discrepancy, DiscrepancyListParams, DiscrepancyResolve } from "@/types/discrepancies"

interface ReadOptions {
  signal?: AbortSignal
}

/** `GET /discrepancies` [receipts.read]. */
export function listDiscrepancies(
  params: DiscrepancyListParams = {},
  options: ReadOptions = {}
): Promise<Page<Discrepancy>> {
  const query = toQueryString({
    page: params.page,
    page_size: params.page_size,
    customer_id: params.customer_id,
    warehouse_id: params.warehouse_id,
    receipt_order_id: params.receipt_order_id,
    status: params.status,
    discrepancy_type: params.discrepancy_type,
  })
  return apiClient.get<Page<Discrepancy>>(`/discrepancies${query}`, { signal: options.signal })
}

/** `POST /discrepancies/{id}/resolve` [discrepancies.resolve]. */
export function resolveDiscrepancy(id: string, body: DiscrepancyResolve): Promise<Discrepancy> {
  return apiClient.post<Discrepancy>(`/discrepancies/${encodeURIComponent(id)}/resolve`, body)
}
