import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import {
  createCategory,
  getCategoryTree,
  listCategories,
  setCategoryActive,
  updateCategory,
} from "@/services/categories"
import type {
  CategoryCreate,
  CategoryListParams,
  CategoryScope,
  CategoryTreeParams,
  CategoryUpdate,
} from "@/types/categories"

export const categoriesKeys = {
  all: ["categories"] as const,
  list: (params: CategoryListParams) => ["categories", "list", params] as const,
  tree: (params: CategoryTreeParams) => ["categories", "tree", params] as const,
}

export function useCategories(params: CategoryListParams, options: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: categoriesKeys.list(params),
    queryFn: ({ signal }) => listCategories(params, { signal }),
    placeholderData: keepPreviousData,
    enabled: options.enabled ?? true,
  })
}

export function useCategoryTree(params: CategoryTreeParams, options: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: categoriesKeys.tree(params),
    queryFn: ({ signal }) => getCategoryTree(params, { signal }),
    enabled: options.enabled ?? true,
  })
}

/**
 * Opciones de categorías para selects (hasta 100, ordenadas por ruta). Con `customerId` y sin
 * `scope`, el backend devuelve las del cliente y las generales.
 */
export function useCategoryOptions({
  customerId,
  scope,
  onlyActive = true,
  enabled = true,
  excludeId,
}: {
  customerId?: string
  scope?: CategoryScope
  onlyActive?: boolean
  enabled?: boolean
  excludeId?: string
}) {
  const query = useCategories(
    {
      page: 1,
      page_size: 100,
      customer_id: customerId || undefined,
      scope,
      is_active: onlyActive ? true : undefined,
    },
    { enabled }
  )
  const options = (query.data?.items ?? [])
    .filter((category) => category.id !== excludeId)
    .map((category) => ({
      value: category.id,
      label: `${category.path}${category.customer_id === null ? " (general)" : ""}${
        category.is_active ? "" : " (inactiva)"
      }`,
    }))
  return {
    options,
    isLoading: enabled && query.isPending,
    truncated: (query.data?.total ?? 0) > (query.data?.items.length ?? 0),
  }
}

function useInvalidateCategories() {
  const queryClient = useQueryClient()
  // Los productos muestran nombre y ruta de su categoría.
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: categoriesKeys.all }),
      queryClient.invalidateQueries({ queryKey: ["products"] }),
    ])
}

export function useSaveCategory() {
  const invalidate = useInvalidateCategories()
  return useMutation({
    mutationFn: ({ id, body }: { id?: string; body: CategoryCreate | CategoryUpdate }) =>
      id ? updateCategory(id, body as CategoryUpdate) : createCategory(body as CategoryCreate),
    onSuccess: () => invalidate(),
  })
}

export function useSetCategoryActive() {
  const invalidate = useInvalidateCategories()
  return useMutation({
    mutationFn: ({ id, active }: { id: string; active: boolean }) => setCategoryActive(id, active),
    onSuccess: () => invalidate(),
  })
}
