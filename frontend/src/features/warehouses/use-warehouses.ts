import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { useAuth } from "@/features/auth/auth-context"
import {
  createWarehouse,
  getLocationTree,
  getWarehouse,
  listWarehouses,
  setWarehouseActive,
  updateWarehouse,
} from "@/services/warehouses"
import type { WarehouseCreate, WarehouseListParams, WarehouseUpdate } from "@/types/warehouses"

export const warehousesKeys = {
  all: ["warehouses"] as const,
  list: (params: WarehouseListParams) => ["warehouses", "list", params] as const,
  detail: (id: string) => ["warehouses", "detail", id] as const,
  tree: (id: string) => ["warehouses", "detail", id, "tree"] as const,
}

/**
 * Acceso a depósitos y ubicaciones. Los usuarios de cliente (externos) no los ven ni los
 * administran, aunque tuvieran el permiso: el backend igual lo impide.
 */
export function useWarehouseAccess() {
  const { user, hasPermission } = useAuth()
  const isExternal = user?.user_type === "external"
  const canRead = !isExternal && hasPermission("warehouses.read")
  return {
    canRead,
    canManage: canRead && hasPermission("warehouses.manage"),
  }
}

export function useWarehouses(params: WarehouseListParams, options: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: warehousesKeys.list(params),
    queryFn: ({ signal }) => listWarehouses(params, { signal }),
    placeholderData: keepPreviousData,
    enabled: options.enabled ?? true,
  })
}

export function useWarehouse(id: string, options: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: warehousesKeys.detail(id),
    queryFn: ({ signal }) => getWarehouse(id, { signal }),
    enabled: (options.enabled ?? true) && id !== "",
  })
}

export function useLocationTree(warehouseId: string) {
  return useQuery({
    queryKey: warehousesKeys.tree(warehouseId),
    queryFn: ({ signal }) => getLocationTree(warehouseId, { signal }),
  })
}

export function useSaveWarehouse() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id, body }: { id?: string; body: WarehouseCreate | WarehouseUpdate }) =>
      id ? updateWarehouse(id, body as WarehouseUpdate) : createWarehouse(body as WarehouseCreate),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: warehousesKeys.all }),
  })
}

export function useSetWarehouseActive() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id, active }: { id: string; active: boolean }) => setWarehouseActive(id, active),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: warehousesKeys.all }),
  })
}

/** Opciones de depósitos para selects y filtros (hasta 100). */
export function useWarehouseOptions({
  enabled = true,
  onlyActive = false,
}: { enabled?: boolean; onlyActive?: boolean } = {}) {
  const query = useWarehouses(
    { page: 1, page_size: 100, is_active: onlyActive ? true : undefined },
    { enabled }
  )
  const options = (query.data?.items ?? []).map((warehouse) => ({
    value: warehouse.id,
    label: `${warehouse.code} — ${warehouse.name}${warehouse.is_active ? "" : " (inactivo)"}`,
  }))
  return {
    options,
    warehouses: query.data?.items ?? [],
    isLoading: query.isPending && enabled,
    isError: query.isError,
  }
}
