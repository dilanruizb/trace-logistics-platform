import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { listDiscrepancies, resolveDiscrepancy } from "@/services/discrepancies"
import type { DiscrepancyListParams, DiscrepancyResolve } from "@/types/discrepancies"

export const discrepanciesKeys = {
  all: ["discrepancies"] as const,
  list: (params: DiscrepancyListParams) => ["discrepancies", "list", params] as const,
}

export function useDiscrepancies(
  params: DiscrepancyListParams,
  options: { enabled?: boolean } = {}
) {
  return useQuery({
    queryKey: discrepanciesKeys.list(params),
    queryFn: ({ signal }) => listDiscrepancies(params, { signal }),
    placeholderData: keepPreviousData,
    enabled: options.enabled ?? true,
  })
}

export function useResolveDiscrepancy() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: DiscrepancyResolve }) =>
      resolveDiscrepancy(id, body),
    // Resolver mueve mercadería retenida y actualiza los contadores de la orden.
    onSuccess: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: discrepanciesKeys.all }),
        queryClient.invalidateQueries({ queryKey: ["receipt-orders"] }),
        queryClient.invalidateQueries({ queryKey: ["receipts"] }),
        queryClient.invalidateQueries({ queryKey: ["inventory"] }),
      ]),
  })
}
