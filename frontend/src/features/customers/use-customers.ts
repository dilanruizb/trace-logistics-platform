import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { useAuth } from "@/features/auth/auth-context"
import {
  createCustomer,
  createCustomerContact,
  getCustomer,
  listCustomerContacts,
  listCustomers,
  setCustomerActive,
  updateCustomer,
  updateCustomerContact,
} from "@/services/customers"
import type {
  CustomerContactCreate,
  CustomerContactUpdate,
  CustomerCreate,
  CustomerListParams,
  CustomerUpdate,
} from "@/types/customers"

export const customersKeys = {
  all: ["customers"] as const,
  list: (params: CustomerListParams) => ["customers", "list", params] as const,
  detail: (id: string) => ["customers", "detail", id] as const,
  contacts: (id: string) => ["customers", "detail", id, "contacts"] as const,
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

export function useCustomer(id: string) {
  return useQuery({
    queryKey: customersKeys.detail(id),
    queryFn: ({ signal }) => getCustomer(id, { signal }),
  })
}

export function useCustomerContacts(customerId: string) {
  return useQuery({
    queryKey: customersKeys.contacts(customerId),
    queryFn: ({ signal }) => listCustomerContacts(customerId, {}, { signal }),
  })
}

/** Invalida clientes y los datos del catálogo que muestran la razón social del cliente. */
function useInvalidateCustomers() {
  const queryClient = useQueryClient()
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: customersKeys.all }),
      queryClient.invalidateQueries({ queryKey: ["products"] }),
      queryClient.invalidateQueries({ queryKey: ["categories"] }),
    ])
}

export function useCreateCustomer() {
  const invalidate = useInvalidateCustomers()
  return useMutation({
    mutationFn: (body: CustomerCreate) => createCustomer(body),
    onSuccess: () => invalidate(),
  })
}

export function useUpdateCustomer(id: string) {
  const invalidate = useInvalidateCustomers()
  return useMutation({
    mutationFn: (body: CustomerUpdate) => updateCustomer(id, body),
    onSuccess: () => invalidate(),
  })
}

export function useSetCustomerActive() {
  const invalidate = useInvalidateCustomers()
  return useMutation({
    mutationFn: ({ id, active }: { id: string; active: boolean }) => setCustomerActive(id, active),
    onSuccess: () => invalidate(),
  })
}

export function useSaveContact(customerId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({
      contactId,
      body,
    }: {
      contactId?: string
      body: CustomerContactCreate | CustomerContactUpdate
    }) =>
      contactId
        ? updateCustomerContact(customerId, contactId, body)
        : createCustomerContact(customerId, body as CustomerContactCreate),
    // Marcar un contacto como principal desmarca al anterior: se recarga la lista completa.
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: customersKeys.contacts(customerId) }),
  })
}

/**
 * Alcance de clientes del usuario para filtros y formularios. Un usuario externo queda forzado
 * a su propio cliente (el backend lo impone igual); solo se consulta el listado de clientes si el
 * usuario tiene `customers.read`.
 */
export function useCustomerScope() {
  const { user, hasPermission } = useAuth()
  const isExternal = user?.user_type === "external"
  return {
    isExternal,
    ownCustomer: user?.customer ?? null,
    canChooseCustomer: !isExternal && hasPermission("customers.read"),
  }
}

/** Opciones de clientes para selects (hasta 100, ordenadas por el backend). */
export function useCustomerOptions({
  enabled = true,
  onlyActive = false,
}: { enabled?: boolean; onlyActive?: boolean } = {}) {
  const query = useCustomers(
    { page: 1, page_size: 100, is_active: onlyActive ? true : undefined },
    { enabled }
  )
  const options = (query.data?.items ?? []).map((customer) => ({
    value: customer.id,
    label: customer.is_active ? customer.business_name : `${customer.business_name} (inactivo)`,
  }))
  return {
    options,
    isLoading: query.isPending && enabled,
    isError: query.isError,
    truncated: (query.data?.total ?? 0) > (query.data?.items.length ?? 0),
  }
}
