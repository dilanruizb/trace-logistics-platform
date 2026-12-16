import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { isApiError } from "@/services/api-client"
import {
  cancelReceiptOrder,
  closeReceiptOrder,
  createReceipt,
  createReceiptOrder,
  getReceiptOrder,
  listReceiptOrders,
  updateReceiptOrder,
} from "@/services/receipt-orders"
import type {
  ReceiptCreate,
  ReceiptOrderCreate,
  ReceiptOrderListParams,
  ReceiptOrderUpdate,
} from "@/types/receipts"

export const receiptOrdersKeys = {
  all: ["receipt-orders"] as const,
  list: (params: ReceiptOrderListParams) => ["receipt-orders", "list", params] as const,
  detail: (id: string) => ["receipt-orders", "detail", id] as const,
}

export function useReceiptOrders(
  params: ReceiptOrderListParams,
  options: { enabled?: boolean } = {}
) {
  return useQuery({
    queryKey: receiptOrdersKeys.list(params),
    queryFn: ({ signal }) => listReceiptOrders(params, { signal }),
    placeholderData: keepPreviousData,
    enabled: options.enabled ?? true,
  })
}

export function useReceiptOrder(id: string) {
  return useQuery({
    queryKey: receiptOrdersKeys.detail(id),
    queryFn: ({ signal }) => getReceiptOrder(id, { signal }),
  })
}

/** Una recepción o un cierre cambian órdenes, recepciones, discrepancias y existencias. */
export function useInvalidateReceiving() {
  const queryClient = useQueryClient()
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: receiptOrdersKeys.all }),
      queryClient.invalidateQueries({ queryKey: ["receipts"] }),
      queryClient.invalidateQueries({ queryKey: ["discrepancies"] }),
      queryClient.invalidateQueries({ queryKey: ["inventory"] }),
      // Las recepciones pueden crear lotes y series.
      queryClient.invalidateQueries({ queryKey: ["lots"] }),
      queryClient.invalidateQueries({ queryKey: ["serials"] }),
    ])
}

export function useCreateReceiptOrder() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: ReceiptOrderCreate) => createReceiptOrder(body),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: receiptOrdersKeys.all }),
  })
}

export function useUpdateReceiptOrder(id: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: ReceiptOrderUpdate) => updateReceiptOrder(id, body),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: receiptOrdersKeys.all }),
  })
}

export function useCancelReceiptOrder() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => cancelReceiptOrder(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: receiptOrdersKeys.all }),
  })
}

export function useCloseReceiptOrder() {
  const invalidate = useInvalidateReceiving()
  return useMutation({
    mutationFn: ({ id, reason }: { id: string; reason: string }) =>
      closeReceiptOrder(id, { reason }),
    onSuccess: () => invalidate(),
  })
}

export function useCreateReceipt(orderId: string) {
  const invalidate = useInvalidateReceiving()
  return useMutation({
    mutationFn: ({ body, idempotencyKey }: { body: ReceiptCreate; idempotencyKey: string }) =>
      createReceipt(orderId, body, idempotencyKey),
    onSuccess: () => invalidate(),
    // La clave ya se usó con otro envío: la orden pudo haber cambiado (refresca lo pendiente).
    onError: (error) => {
      if (isApiError(error) && error.code === "idempotency_key_conflict") void invalidate()
    },
  })
}
