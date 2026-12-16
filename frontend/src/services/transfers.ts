import { apiClient, toQueryString } from "@/services/api-client"
import type { Page } from "@/types/api"
import type {
  Transfer,
  TransferCancel,
  TransferCreate,
  TransferListParams,
  TransferReceive,
} from "@/types/transfers"

interface ReadOptions {
  signal?: AbortSignal
}

const base = (id: string) => `/inventory/transfers/${encodeURIComponent(id)}`

/** `GET /inventory/transfers` [inventory.read]. */
export function listTransfers(
  params: TransferListParams = {},
  options: ReadOptions = {}
): Promise<Page<Transfer>> {
  const query = toQueryString({
    page: params.page,
    page_size: params.page_size,
    customer_id: params.customer_id,
    warehouse_id: params.warehouse_id,
    status: params.status,
  })
  return apiClient.get<Page<Transfer>>(`/inventory/transfers${query}`, { signal: options.signal })
}

/** `GET /inventory/transfers/{id}` [inventory.read]. */
export function getTransfer(id: string, options: ReadOptions = {}): Promise<Transfer> {
  return apiClient.get<Transfer>(base(id), { signal: options.signal })
}

/** `POST /inventory/transfers` [inventory.move]: despacha la mercadería (queda en tránsito). */
export function createTransfer(body: TransferCreate): Promise<Transfer> {
  return apiClient.post<Transfer>("/inventory/transfers", body)
}

/** `POST /inventory/transfers/{id}/receive` [inventory.move]. */
export function receiveTransfer(id: string, body: TransferReceive): Promise<Transfer> {
  return apiClient.post<Transfer>(`${base(id)}/receive`, body)
}

/** `POST /inventory/transfers/{id}/cancel` [inventory.move] (solo en tránsito). */
export function cancelTransfer(id: string, body: TransferCancel): Promise<Transfer> {
  return apiClient.post<Transfer>(`${base(id)}/cancel`, body)
}
