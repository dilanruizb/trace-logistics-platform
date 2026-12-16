import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { productsKeys } from "@/features/products/use-products"
import {
  createIdentifier,
  listProductIdentifiers,
  lookupCode,
  updateIdentifier,
} from "@/services/identifiers"
import type { IdentifierCreate, IdentifierUpdate } from "@/types/identifiers"

export function useProductIdentifiers(productId: string) {
  return useQuery({
    queryKey: productsKeys.identifiers(productId),
    queryFn: ({ signal }) => listProductIdentifiers(productId, {}, { signal }),
  })
}

/** Invalida los identificadores y el detalle del producto (contador `identifiers_count`). */
function useInvalidateProduct(productId: string) {
  const queryClient = useQueryClient()
  return () => queryClient.invalidateQueries({ queryKey: productsKeys.detail(productId) })
}

export function useCreateIdentifier(productId: string) {
  const invalidate = useInvalidateProduct(productId)
  return useMutation({
    mutationFn: (body: IdentifierCreate) => createIdentifier(productId, body),
    onSuccess: () => invalidate(),
  })
}

export function useUpdateIdentifier(productId: string) {
  const invalidate = useInvalidateProduct(productId)
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: IdentifierUpdate }) =>
      updateIdentifier(id, body),
    onSuccess: () => invalidate(),
  })
}

/** Búsqueda por código (cada escaneo es un evento: se ejecuta aunque el código se repita). */
export function useLookup() {
  return useMutation({
    mutationFn: ({ code, customerId }: { code: string; customerId?: string }) =>
      lookupCode(code, { customer_id: customerId }),
  })
}
