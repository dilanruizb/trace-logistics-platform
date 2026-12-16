import { useQuery } from "@tanstack/react-query"

import { useAuth } from "@/features/auth/auth-context"
import { listRequestWarehouseOptions } from "@/services/requests"
import type { SelectOption } from "@/components/form-fields"

export const requestWarehousesKey = ["requests", "warehouse-options"] as const

/**
 * Depósitos activos para solicitudes (`GET /requests/warehouse-options`), para internos y
 * usuarios de cliente con `orders.create` o `requests.read`. Si se edita una solicitud cuyo
 * depósito ya no está activo, se agrega como opción para no perder el valor.
 */
export function useRequestWarehouseOptions(current?: { id: string; code: string } | null) {
  const { hasPermission } = useAuth()
  const enabled = hasPermission("orders.create") || hasPermission("requests.read")
  const query = useQuery({
    queryKey: requestWarehousesKey,
    queryFn: ({ signal }) => listRequestWarehouseOptions({ signal }),
    enabled,
    staleTime: 5 * 60 * 1000,
  })

  let options: SelectOption[] = (query.data ?? []).map((warehouse) => ({
    value: warehouse.id,
    label: `${warehouse.code} — ${warehouse.name}${warehouse.city ? ` (${warehouse.city})` : ""}`,
  }))
  if (current && !options.some((option) => option.value === current.id)) {
    options = [{ value: current.id, label: current.code }, ...options]
  }
  return {
    options,
    enabled,
    isLoading: enabled && query.isPending,
    isError: query.isError,
  }
}
