import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import {
  allocateOrder,
  cancelOrder,
  closeOrderShort,
  createPickingOrder,
  getAvailability,
  getDispatchReadiness,
  getOrder,
  getOrderHistory,
  listOrders,
} from "@/services/orders"
import type {
  AvailabilityParams,
  CloseShortBody,
  OrderListParams,
  PickingOrderCreate,
} from "@/types/orders"

export const ordersKeys = {
  all: ["orders"] as const,
  list: (params: OrderListParams) => ["orders", "list", params] as const,
  detail: (id: string) => ["orders", "detail", id] as const,
  history: (id: string) => ["orders", "detail", id, "history"] as const,
  readiness: (id: string) => ["orders", "detail", id, "readiness"] as const,
}

export function useOrders(params: OrderListParams) {
  return useQuery({
    queryKey: ordersKeys.list(params),
    queryFn: ({ signal }) => listOrders(params, { signal }),
    placeholderData: keepPreviousData,
  })
}

export function useOrder(id: string) {
  return useQuery({
    queryKey: ordersKeys.detail(id),
    queryFn: ({ signal }) => getOrder(id, { signal }),
  })
}

export function useOrderHistory(id: string) {
  return useQuery({
    queryKey: ordersKeys.history(id),
    queryFn: ({ signal }) => getOrderHistory(id, { signal }),
  })
}

export function useDispatchReadiness(id: string, options: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: ordersKeys.readiness(id),
    queryFn: ({ signal }) => getDispatchReadiness(id, { signal }),
    enabled: options.enabled ?? true,
  })
}

/**
 * Disponibilidad en vivo (`GET /availability`). `params = null` (faltan cliente, depósito o
 * producto) no consulta.
 */
export function useAvailability(params: AvailabilityParams | null) {
  return useQuery({
    queryKey: ["availability", params] as const,
    queryFn: ({ signal }) => getAvailability(params!, { signal }),
    enabled: params !== null && params.product_ids.length > 0,
    staleTime: 15_000,
  })
}

/** Las operaciones de pedido cambian reservas, existencias, preparaciones y el historial. */
export function useInvalidateOrders() {
  const queryClient = useQueryClient()
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: ordersKeys.all }),
      queryClient.invalidateQueries({ queryKey: ["picking-orders"] }),
      queryClient.invalidateQueries({ queryKey: ["picking-differences"] }),
      queryClient.invalidateQueries({ queryKey: ["reservations"] }),
      queryClient.invalidateQueries({ queryKey: ["inventory"] }),
      queryClient.invalidateQueries({ queryKey: ["availability"] }),
    ])
}

export function useAllocateOrder() {
  const invalidate = useInvalidateOrders()
  return useMutation({
    mutationFn: (id: string) => allocateOrder(id),
    onSuccess: () => invalidate(),
  })
}

export function useCloseOrderShort(id: string) {
  const invalidate = useInvalidateOrders()
  return useMutation({
    mutationFn: (body: CloseShortBody) => closeOrderShort(id, body),
    onSuccess: () => invalidate(),
  })
}

export function useCancelOrder() {
  const invalidate = useInvalidateOrders()
  return useMutation({
    mutationFn: ({ id, reason }: { id: string; reason: string }) => cancelOrder(id, { reason }),
    onSuccess: () => invalidate(),
  })
}

export function useCreatePickingOrder(orderId: string) {
  const invalidate = useInvalidateOrders()
  return useMutation({
    mutationFn: (body: PickingOrderCreate) => createPickingOrder(orderId, body),
    onSuccess: () => invalidate(),
  })
}
