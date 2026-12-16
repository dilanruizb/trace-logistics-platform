import { apiClient, toQueryString } from "@/services/api-client"
import type { Page } from "@/types/api"
import type { Customer, CustomerListParams } from "@/types/customers"

interface ReadOptions {
  signal?: AbortSignal
}

/** `GET /customers` [customers.read]: listado paginado; un usuario externo solo ve su cliente. */
export function listCustomers(
  params: CustomerListParams = {},
  options: ReadOptions = {}
): Promise<Page<Customer>> {
  const query = toQueryString({
    page: params.page,
    page_size: params.page_size,
    q: params.q?.trim(),
    is_active: params.is_active,
  })
  return apiClient.get<Page<Customer>>(`/customers${query}`, { signal: options.signal })
}

/** `GET /customers/{id}` [customers.read]. */
export function getCustomer(id: string, options: ReadOptions = {}): Promise<Customer> {
  return apiClient.get<Customer>(`/customers/${encodeURIComponent(id)}`, {
    signal: options.signal,
  })
}
