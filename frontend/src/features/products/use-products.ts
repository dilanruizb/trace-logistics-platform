import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import {
  createProduct,
  getProduct,
  listProducts,
  setProductActive,
  transferProductOwner,
  updateProduct,
} from "@/services/products"
import type {
  ProductCreate,
  ProductListParams,
  ProductTransferOwner,
  ProductUpdate,
} from "@/types/products"

export const productsKeys = {
  all: ["products"] as const,
  list: (params: ProductListParams) => ["products", "list", params] as const,
  detail: (id: string) => ["products", "detail", id] as const,
  identifiers: (id: string) => ["products", "detail", id, "identifiers"] as const,
}

export function useProducts(params: ProductListParams, options: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: productsKeys.list(params),
    queryFn: ({ signal }) => listProducts(params, { signal }),
    placeholderData: keepPreviousData,
    enabled: options.enabled ?? true,
  })
}

export function useProduct(id: string) {
  return useQuery({
    queryKey: productsKeys.detail(id),
    queryFn: ({ signal }) => getProduct(id, { signal }),
  })
}

export function useSaveProduct() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id, body }: { id?: string; body: ProductCreate | ProductUpdate }) =>
      id ? updateProduct(id, body as ProductUpdate) : createProduct(body as ProductCreate),
    onSuccess: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: productsKeys.all }),
        // Lotes y series muestran SKU y nombre del producto.
        queryClient.invalidateQueries({ queryKey: ["lots"] }),
        queryClient.invalidateQueries({ queryKey: ["serials"] }),
      ]),
  })
}

export function useSetProductActive() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id, active }: { id: string; active: boolean }) => setProductActive(id, active),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: productsKeys.all }),
  })
}

export function useTransferProductOwner(id: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: ProductTransferOwner) => transferProductOwner(id, body),
    // Identificadores, lotes y series acompañan al producto: cambia su cliente.
    onSuccess: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: productsKeys.all }),
        queryClient.invalidateQueries({ queryKey: ["lots"] }),
        queryClient.invalidateQueries({ queryKey: ["serials"] }),
      ]),
  })
}
