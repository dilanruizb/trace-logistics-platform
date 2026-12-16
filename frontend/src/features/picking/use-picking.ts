import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import {
  assignPickingOrder,
  cancelPickingOrder,
  completePickingOrder,
  confirmPickingLine,
  getPickingOrder,
  listPickingDifferences,
  listPickingOrders,
  reviewPickingDifference,
  startPickingOrder,
} from "@/services/picking"
import { isApiError } from "@/services/api-client"
import type {
  PickConfirmBody,
  PickingDifferenceListParams,
  PickingListParams,
} from "@/types/picking"

export const pickingKeys = {
  all: ["picking-orders"] as const,
  list: (params: PickingListParams) => ["picking-orders", "list", params] as const,
  detail: (id: string) => ["picking-orders", "detail", id] as const,
  differences: (params: PickingDifferenceListParams) =>
    ["picking-differences", "list", params] as const,
}

export function usePickingOrders(params: PickingListParams, options: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: pickingKeys.list(params),
    queryFn: ({ signal }) => listPickingOrders(params, { signal }),
    placeholderData: keepPreviousData,
    enabled: options.enabled ?? true,
  })
}

export function usePickingOrder(id: string) {
  return useQuery({
    queryKey: pickingKeys.detail(id),
    queryFn: ({ signal }) => getPickingOrder(id, { signal }),
  })
}

export function usePickingDifferences(params: PickingDifferenceListParams) {
  return useQuery({
    queryKey: pickingKeys.differences(params),
    queryFn: ({ signal }) => listPickingDifferences(params, { signal }),
    placeholderData: keepPreviousData,
  })
}

/** La preparación mueve mercadería y cambia el pedido, sus reservas y las diferencias. */
function useInvalidatePicking() {
  const queryClient = useQueryClient()
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: pickingKeys.all }),
      queryClient.invalidateQueries({ queryKey: ["picking-differences"] }),
      queryClient.invalidateQueries({ queryKey: ["orders"] }),
      queryClient.invalidateQueries({ queryKey: ["reservations"] }),
      queryClient.invalidateQueries({ queryKey: ["inventory"] }),
      queryClient.invalidateQueries({ queryKey: ["availability"] }),
    ])
}

export type PickingAction = "start" | "complete"

export function usePickingAction() {
  const invalidate = useInvalidatePicking()
  return useMutation({
    mutationFn: ({ id, action }: { id: string; action: PickingAction }) =>
      action === "start" ? startPickingOrder(id) : completePickingOrder(id),
    onSuccess: () => invalidate(),
  })
}

export function useAssignPicking() {
  const invalidate = useInvalidatePicking()
  return useMutation({
    mutationFn: ({ id, userId }: { id: string; userId: string }) => assignPickingOrder(id, userId),
    onSuccess: () => invalidate(),
  })
}

export function useCancelPicking() {
  const invalidate = useInvalidatePicking()
  return useMutation({
    mutationFn: ({ id, reason }: { id: string; reason: string }) => cancelPickingOrder(id, reason),
    onSuccess: () => invalidate(),
  })
}

export function useConfirmPickingLine(pickingId: string) {
  const queryClient = useQueryClient()
  const invalidate = useInvalidatePicking()
  return useMutation({
    mutationFn: ({ lineId, body }: { lineId: string; body: PickConfirmBody }) =>
      confirmPickingLine(pickingId, lineId, body),
    onSuccess: () => invalidate(),
    onError: (error) => {
      // `409 reservation_changed`: la reserva de la línea cambió por otra operación; se recarga
      // la preparación para mostrar su estado real.
      if (isApiError(error) && error.code === "reservation_changed") {
        void queryClient.invalidateQueries({ queryKey: pickingKeys.detail(pickingId) })
      }
    },
  })
}

export function useReviewDifference() {
  const invalidate = useInvalidatePicking()
  return useMutation({
    mutationFn: ({ id, notes }: { id: string; notes: string }) =>
      reviewPickingDifference(id, notes),
    onSuccess: () => invalidate(),
  })
}
