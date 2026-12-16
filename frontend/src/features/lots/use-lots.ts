import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { productsKeys } from "@/features/products/use-products"
import { createLot, listLots, updateLot } from "@/services/lots"
import type { LotCreate, LotListParams, LotUpdate } from "@/types/lots"

export const lotsKeys = {
  all: ["lots"] as const,
  list: (params: LotListParams) => ["lots", "list", params] as const,
}

export function useLots(params: LotListParams, options: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: lotsKeys.list(params),
    queryFn: ({ signal }) => listLots(params, { signal }),
    placeholderData: keepPreviousData,
    enabled: options.enabled ?? true,
  })
}

export function useSaveLot() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id, body }: { id?: string; body: LotCreate | LotUpdate }) =>
      id ? updateLot(id, body as LotUpdate) : createLot(body as LotCreate),
    // El producto muestra la cantidad de lotes (`lots_count`) y la búsqueda por código los incluye.
    onSuccess: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: lotsKeys.all }),
        queryClient.invalidateQueries({ queryKey: productsKeys.all }),
      ]),
  })
}
