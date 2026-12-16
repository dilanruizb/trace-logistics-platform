import { apiClient, toQueryString } from "@/services/api-client"
import type { Page } from "@/types/api"
import type { UserRef } from "@/types/common"
import type {
  PickConfirmBody,
  PickingDifference,
  PickingDifferenceListParams,
  PickingListParams,
  PickingOrder,
} from "@/types/picking"

interface ReadOptions {
  signal?: AbortSignal
}

const base = (id: string) => `/picking-orders/${encodeURIComponent(id)}`

/** `GET /picking-orders` [picking.read]. */
export function listPickingOrders(
  params: PickingListParams = {},
  options: ReadOptions = {}
): Promise<Page<PickingOrder>> {
  const query = toQueryString({
    page: params.page,
    page_size: params.page_size,
    q: params.q?.trim(),
    customer_id: params.customer_id,
    warehouse_id: params.warehouse_id,
    status: params.status,
    assigned_to_me: params.assigned_to_me ? true : undefined,
    order_id: params.order_id,
  })
  return apiClient.get<Page<PickingOrder>>(`/picking-orders${query}`, { signal: options.signal })
}

/** `GET /picking-orders/{id}` [picking.read]. */
export function getPickingOrder(id: string, options: ReadOptions = {}): Promise<PickingOrder> {
  return apiClient.get<PickingOrder>(base(id), { signal: options.signal })
}

/**
 * `GET /picking-orders/{id}/assignable-users` [picking.manage]: internos activos con
 * `picking.execute` sobre el cliente de la preparación.
 */
export function listAssignableUsers(id: string, options: ReadOptions = {}): Promise<UserRef[]> {
  return apiClient.get<UserRef[]>(`${base(id)}/assignable-users`, { signal: options.signal })
}

/** `POST /picking-orders/{id}/assign` [picking.manage]. */
export function assignPickingOrder(id: string, assignedToId: string): Promise<PickingOrder> {
  return apiClient.post<PickingOrder>(`${base(id)}/assign`, { assigned_to_id: assignedToId })
}

/** `POST /picking-orders/{id}/start` [picking.execute]: `PENDING` → `IN_PROGRESS`. */
export function startPickingOrder(id: string): Promise<PickingOrder> {
  return apiClient.post<PickingOrder>(`${base(id)}/start`)
}

/** `POST /picking-orders/{id}/lines/{line_id}/confirm` [picking.execute]. */
export function confirmPickingLine(
  id: string,
  lineId: string,
  body: PickConfirmBody
): Promise<PickingOrder> {
  return apiClient.post<PickingOrder>(
    `${base(id)}/lines/${encodeURIComponent(lineId)}/confirm`,
    body
  )
}

/** `POST /picking-orders/{id}/complete` [picking.execute]. */
export function completePickingOrder(id: string): Promise<PickingOrder> {
  return apiClient.post<PickingOrder>(`${base(id)}/complete`)
}

/** `POST /picking-orders/{id}/cancel` [picking.manage]. */
export function cancelPickingOrder(id: string, reason: string): Promise<PickingOrder> {
  return apiClient.post<PickingOrder>(`${base(id)}/cancel`, { reason })
}

/** `GET /picking-differences` [picking.read, solo internos]. */
export function listPickingDifferences(
  params: PickingDifferenceListParams = {},
  options: ReadOptions = {}
): Promise<Page<PickingDifference>> {
  const query = toQueryString({
    page: params.page,
    page_size: params.page_size,
    customer_id: params.customer_id,
    warehouse_id: params.warehouse_id,
    order_id: params.order_id,
    reviewed: params.reviewed,
  })
  return apiClient.get<Page<PickingDifference>>(`/picking-differences${query}`, {
    signal: options.signal,
  })
}

/** `POST /picking-differences/{id}/review` [orders.manage]. */
export function reviewPickingDifference(id: string, notes: string): Promise<PickingDifference> {
  return apiClient.post<PickingDifference>(
    `/picking-differences/${encodeURIComponent(id)}/review`,
    { notes }
  )
}
