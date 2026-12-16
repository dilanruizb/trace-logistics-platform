import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { getReceipt, listReceipts, uploadEvidence } from "@/services/receipts"
import type { ReceiptListParams } from "@/types/receipts"

export const receiptsKeys = {
  all: ["receipts"] as const,
  list: (params: ReceiptListParams) => ["receipts", "list", params] as const,
  detail: (id: string) => ["receipts", "detail", id] as const,
}

export function useReceipts(params: ReceiptListParams, options: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: receiptsKeys.list(params),
    queryFn: ({ signal }) => listReceipts(params, { signal }),
    placeholderData: keepPreviousData,
    enabled: options.enabled ?? true,
  })
}

export function useReceipt(id: string) {
  return useQuery({
    queryKey: receiptsKeys.detail(id),
    queryFn: ({ signal }) => getReceipt(id, { signal }),
  })
}

export function useUploadEvidence(receiptId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ file, description }: { file: File; description: string | null }) =>
      uploadEvidence(receiptId, file, description),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: receiptsKeys.detail(receiptId) }),
  })
}
