import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import {
  approveRequest,
  cancelRequest,
  createRequest,
  getRequest,
  listPendingApprovals,
  listRequests,
  rejectRequest,
  submitRequest,
  updateRequest,
  uploadAttachment,
  withdrawRequest,
} from "@/services/requests"
import type {
  ApproveBody,
  PendingApprovalParams,
  RejectBody,
  RequestCreate,
  RequestListParams,
  RequestUpdate,
} from "@/types/requests"

export const requestsKeys = {
  all: ["requests"] as const,
  list: (params: RequestListParams) => ["requests", "list", params] as const,
  detail: (id: string) => ["requests", "detail", id] as const,
  pending: (params: PendingApprovalParams) => ["requests", "pending", params] as const,
}

export function useRequests(params: RequestListParams) {
  return useQuery({
    queryKey: requestsKeys.list(params),
    queryFn: ({ signal }) => listRequests(params, { signal }),
    placeholderData: keepPreviousData,
  })
}

export function useRequest(id: string) {
  return useQuery({
    queryKey: requestsKeys.detail(id),
    queryFn: ({ signal }) => getRequest(id, { signal }),
    enabled: id !== "",
  })
}

export function usePendingApprovals(params: PendingApprovalParams) {
  return useQuery({
    queryKey: requestsKeys.pending(params),
    queryFn: ({ signal }) => listPendingApprovals(params, { signal }),
    placeholderData: keepPreviousData,
  })
}

/**
 * Una decisión puede convertir la solicitud en un pedido (con reservas) o en una orden de
 * recepción: se refrescan todos esos datos.
 */
function useInvalidateRequests() {
  const queryClient = useQueryClient()
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: requestsKeys.all }),
      queryClient.invalidateQueries({ queryKey: ["orders"] }),
      queryClient.invalidateQueries({ queryKey: ["receipt-orders"] }),
      queryClient.invalidateQueries({ queryKey: ["reservations"] }),
      queryClient.invalidateQueries({ queryKey: ["inventory"] }),
      queryClient.invalidateQueries({ queryKey: ["availability"] }),
    ])
}

export function useCreateRequest() {
  const invalidate = useInvalidateRequests()
  return useMutation({
    mutationFn: (body: RequestCreate) => createRequest(body),
    onSuccess: () => invalidate(),
  })
}

export function useUpdateRequest(id: string) {
  const invalidate = useInvalidateRequests()
  return useMutation({
    mutationFn: (body: RequestUpdate) => updateRequest(id, body),
    onSuccess: () => invalidate(),
  })
}

export type RequestAction = "submit" | "withdraw" | "cancel"

/** Enviar, retirar (motivo) o cancelar (motivo) una solicitud. */
export function useRequestAction() {
  const invalidate = useInvalidateRequests()
  return useMutation({
    mutationFn: ({
      id,
      action,
      reason,
    }: {
      id: string
      action: RequestAction
      reason?: string
    }) => {
      if (action === "submit") return submitRequest(id)
      if (action === "withdraw") return withdrawRequest(id, { reason: reason ?? "" })
      return cancelRequest(id, { reason: reason ?? "" })
    },
    onSuccess: () => invalidate(),
  })
}

export function useUploadAttachment(requestId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ file, description }: { file: File; description: string | null }) =>
      uploadAttachment(requestId, file, description),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: requestsKeys.detail(requestId) }),
  })
}

export function useApproveRequest(id: string) {
  const invalidate = useInvalidateRequests()
  return useMutation({
    mutationFn: (body: ApproveBody) => approveRequest(id, body),
    onSuccess: () => invalidate(),
  })
}

export function useRejectRequest(id: string) {
  const invalidate = useInvalidateRequests()
  return useMutation({
    mutationFn: (body: RejectBody) => rejectRequest(id, body),
    onSuccess: () => invalidate(),
  })
}
