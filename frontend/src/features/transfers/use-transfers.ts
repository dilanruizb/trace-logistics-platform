import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import {
  cancelTransfer,
  createTransfer,
  getTransfer,
  listTransfers,
  receiveTransfer,
} from "@/services/transfers"
import type { TransferCreate, TransferListParams } from "@/types/transfers"

export const transfersKeys = {
  all: ["transfers"] as const,
  list: (params: TransferListParams) => ["transfers", "list", params] as const,
  detail: (id: string) => ["transfers", "detail", id] as const,
}

export function useTransfers(params: TransferListParams) {
  return useQuery({
    queryKey: transfersKeys.list(params),
    queryFn: ({ signal }) => listTransfers(params, { signal }),
    placeholderData: keepPreviousData,
  })
}

export function useTransfer(id: string) {
  return useQuery({
    queryKey: transfersKeys.detail(id),
    queryFn: ({ signal }) => getTransfer(id, { signal }),
  })
}

function useInvalidateTransfers() {
  const queryClient = useQueryClient()
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: transfersKeys.all }),
      queryClient.invalidateQueries({ queryKey: ["inventory"] }),
    ])
}

export function useCreateTransfer() {
  const invalidate = useInvalidateTransfers()
  return useMutation({
    mutationFn: (body: TransferCreate) => createTransfer(body),
    onSuccess: () => invalidate(),
  })
}

export function useReceiveTransfer() {
  const invalidate = useInvalidateTransfers()
  return useMutation({
    mutationFn: ({ id, locationId }: { id: string; locationId?: string }) =>
      receiveTransfer(id, locationId ? { location_id: locationId } : {}),
    onSuccess: () => invalidate(),
  })
}

export function useCancelTransfer() {
  const invalidate = useInvalidateTransfers()
  return useMutation({
    mutationFn: ({ id, reason }: { id: string; reason: string }) => cancelTransfer(id, { reason }),
    onSuccess: () => invalidate(),
  })
}
