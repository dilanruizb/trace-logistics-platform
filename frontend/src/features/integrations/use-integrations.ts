import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import {
  createIntegrationEndpoint,
  getIntegrationStatus,
  listIntegrationDeliveries,
  listIntegrationEndpoints,
  retryIntegrationDelivery,
  testIntegrationEndpoint,
  updateIntegrationEndpoint,
} from "@/services/notifications"
import type {
  IntegrationDeliveryListParams,
  IntegrationEndpointCreate,
  IntegrationEndpointListParams,
  IntegrationEndpointUpdate,
} from "@/types/notifications"

export const integrationsKeys = {
  all: ["integrations"] as const,
  endpoints: (params: IntegrationEndpointListParams) =>
    ["integrations", "endpoints", params] as const,
  deliveries: (params: IntegrationDeliveryListParams) =>
    ["integrations", "deliveries", params] as const,
  status: ["integrations", "status"] as const,
}

export function useIntegrationStatus(enabled = true) {
  return useQuery({
    queryKey: integrationsKeys.status,
    queryFn: ({ signal }) => getIntegrationStatus({ signal }),
    enabled,
    retry: false,
  })
}

export function useIntegrationEndpoints(params: IntegrationEndpointListParams) {
  return useQuery({
    queryKey: integrationsKeys.endpoints(params),
    queryFn: ({ signal }) => listIntegrationEndpoints(params, { signal }),
    placeholderData: keepPreviousData,
  })
}

export function useIntegrationDeliveries(params: IntegrationDeliveryListParams) {
  return useQuery({
    queryKey: integrationsKeys.deliveries(params),
    queryFn: ({ signal }) => listIntegrationDeliveries(params, { signal }),
    placeholderData: keepPreviousData,
  })
}

export function useSaveIntegrationEndpoint() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (input: {
      id?: string
      body: IntegrationEndpointCreate | IntegrationEndpointUpdate
    }) =>
      input.id
        ? updateIntegrationEndpoint(input.id, input.body as IntegrationEndpointUpdate)
        : createIntegrationEndpoint(input.body as IntegrationEndpointCreate),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: integrationsKeys.all }),
  })
}

export function useTestIntegrationEndpoint() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => testIntegrationEndpoint(id),
    // El ping queda registrado como una entrega más.
    onSettled: () => queryClient.invalidateQueries({ queryKey: integrationsKeys.all }),
  })
}

export function useRetryIntegrationDelivery() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => retryIntegrationDelivery(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: integrationsKeys.all }),
  })
}
