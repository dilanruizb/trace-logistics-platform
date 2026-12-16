import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { productsKeys } from "@/features/products/use-products"
import { createSerial, listSerials, updateSerial } from "@/services/serials"
import type { SerialCreate, SerialListParams, SerialUpdate } from "@/types/serials"

export const serialsKeys = {
  all: ["serials"] as const,
  list: (params: SerialListParams) => ["serials", "list", params] as const,
}

export function useSerials(params: SerialListParams, options: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: serialsKeys.list(params),
    queryFn: ({ signal }) => listSerials(params, { signal }),
    placeholderData: keepPreviousData,
    enabled: options.enabled ?? true,
  })
}

export function useSaveSerial() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id, body }: { id?: string; body: SerialCreate | SerialUpdate }) =>
      id ? updateSerial(id, body as SerialUpdate) : createSerial(body as SerialCreate),
    onSuccess: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: serialsKeys.all }),
        queryClient.invalidateQueries({ queryKey: productsKeys.all }),
      ]),
  })
}
