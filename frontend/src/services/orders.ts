import { apiClient, toQueryString } from "@/services/api-client"
import type { Page } from "@/types/api"
import type {
  AllocateResult,
  AvailabilityParams,
  CloseShortBody,
  DispatchReadiness,
  Order,
  OrderCancelBody,
  OrderEvent,
  OrderListParams,
  PickingOrderCreate,
  ProductAvailability,
} from "@/types/orders"
import type { PickingOrder } from "@/types/picking"

interface ReadOptions {
  signal?: AbortSignal
}

const base = (id: string) => `/orders/${encodeURIComponent(id)}`

/** `GET /orders` [orders.read]. */
export function listOrders(
  params: OrderListParams = {},
  options: ReadOptions = {}
): Promise<Page<Order>> {
  const query = toQueryString({
    page: params.page,
    page_size: params.page_size,
    q: params.q?.trim(),
    customer_id: params.customer_id,
    warehouse_id: params.warehouse_id,
    status: params.status,
    order_type: params.order_type,
    priority: params.priority,
    date_from: params.date_from,
    date_to: params.date_to,
  })
  return apiClient.get<Page<Order>>(`/orders${query}`, { signal: options.signal })
}

/** `GET /orders/{id}` [orders.read]. */
export function getOrder(id: string, options: ReadOptions = {}): Promise<Order> {
  return apiClient.get<Order>(base(id), { signal: options.signal })
}

/** `GET /orders/{id}/history` [orders.read] → `{items: OrderEvent[]}`. */
export async function getOrderHistory(
  id: string,
  options: ReadOptions = {}
): Promise<OrderEvent[]> {
  const payload = await apiClient.get<{ items: OrderEvent[] }>(`${base(id)}/history`, {
    signal: options.signal,
  })
  return payload.items
}

/** `GET /orders/{id}/dispatch-readiness` [orders.read, solo internos]. */
export function getDispatchReadiness(
  id: string,
  options: ReadOptions = {}
): Promise<DispatchReadiness> {
  return apiClient.get<DispatchReadiness>(`${base(id)}/dispatch-readiness`, {
    signal: options.signal,
  })
}

/**
 * `POST /orders/{id}/allocate` [orders.manage]: reserva lo pendiente sin reservar. Devuelve el
 * pedido con `skipped` (líneas que no se pudieron reservar).
 */
export function allocateOrder(id: string): Promise<AllocateResult> {
  return apiClient.post<AllocateResult>(`${base(id)}/allocate`)
}

/** `POST /orders/{id}/close-short` [orders.manage]: acepta faltantes. */
export function closeOrderShort(id: string, body: CloseShortBody): Promise<Order> {
  return apiClient.post<Order>(`${base(id)}/close-short`, body)
}

/** `POST /orders/{id}/cancel` [orders.manage]. */
export function cancelOrder(id: string, body: OrderCancelBody): Promise<Order> {
  return apiClient.post<Order>(`${base(id)}/cancel`, body)
}

/** `POST /orders/{id}/picking-orders` [picking.manage]. */
export function createPickingOrder(id: string, body: PickingOrderCreate): Promise<PickingOrder> {
  return apiClient.post<PickingOrder>(`${base(id)}/picking-orders`, body)
}

/** `GET /availability` [orders.read] → `{items}`: disponible por producto (como las reservas FEFO). */
export async function getAvailability(
  params: AvailabilityParams,
  options: ReadOptions = {}
): Promise<ProductAvailability[]> {
  const query = toQueryString({
    customer_id: params.customer_id,
    warehouse_id: params.warehouse_id,
    product_ids: params.product_ids.join(","),
    lot_id: params.lot_id,
  })
  const payload = await apiClient.get<{ items: ProductAvailability[] }>(`/availability${query}`, {
    signal: options.signal,
  })
  return payload.items
}
