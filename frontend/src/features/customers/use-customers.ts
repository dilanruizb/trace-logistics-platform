import { keepPreviousData, useQuery } from "@tanstack/react-query"

import { listCustomers } from "@/services/customers"
import type { CustomerListParams } from "@/types/customers"

export const customersKeys = {
  all: ["customers"] as const,
  list: (params: CustomerListParams) => ["customers", "list", params] as const,
}

/** Listado paginado de clientes (`GET /customers`). Mantiene la página anterior al paginar. */
export function useCustomers(params: CustomerListParams, options: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: customersKeys.list(params),
    queryFn: ({ signal }) => listCustomers(params, { signal }),
    placeholderData: keepPreviousData,
    enabled: options.enabled ?? true,
  })
}
