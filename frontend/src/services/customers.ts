import { apiClient, toQueryString } from "@/services/api-client"
import type { Page } from "@/types/api"
import type {
  Customer,
  CustomerContact,
  CustomerContactCreate,
  CustomerContactUpdate,
  CustomerCreate,
  CustomerListParams,
  CustomerUpdate,
} from "@/types/customers"

interface ReadOptions {
  signal?: AbortSignal
}

const base = (id: string) => `/customers/${encodeURIComponent(id)}`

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
  return apiClient.get<Customer>(base(id), { signal: options.signal })
}

/** `POST /customers` [customers.create]. 409 `tax_identifier_already_exists`. */
export function createCustomer(body: CustomerCreate): Promise<Customer> {
  return apiClient.post<Customer>("/customers", body)
}

/** `PATCH /customers/{id}` [customers.update] (todo menos `tax_identifier`). */
export function updateCustomer(id: string, body: CustomerUpdate): Promise<Customer> {
  return apiClient.patch<Customer>(base(id), body)
}

/** `POST /customers/{id}/disable` | `/enable` [customers.disable]. */
export function setCustomerActive(id: string, active: boolean): Promise<Customer> {
  return apiClient.post<Customer>(`${base(id)}/${active ? "enable" : "disable"}`)
}

/** `GET /customers/{id}/contacts` [customers.read] (sin paginar). */
export function listCustomerContacts(
  customerId: string,
  params: { is_active?: boolean } = {},
  options: ReadOptions = {}
): Promise<CustomerContact[]> {
  const query = toQueryString({ is_active: params.is_active })
  return apiClient.get<CustomerContact[]>(`${base(customerId)}/contacts${query}`, {
    signal: options.signal,
  })
}

/** `POST /customers/{id}/contacts` [customers.update]. */
export function createCustomerContact(
  customerId: string,
  body: CustomerContactCreate
): Promise<CustomerContact> {
  return apiClient.post<CustomerContact>(`${base(customerId)}/contacts`, body)
}

/** `PATCH /customers/{id}/contacts/{contact_id}` [customers.update]. */
export function updateCustomerContact(
  customerId: string,
  contactId: string,
  body: CustomerContactUpdate
): Promise<CustomerContact> {
  return apiClient.patch<CustomerContact>(
    `${base(customerId)}/contacts/${encodeURIComponent(contactId)}`,
    body
  )
}
