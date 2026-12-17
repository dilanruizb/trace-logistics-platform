import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { useAuth } from "@/features/auth/auth-context"
import {
  checkCarrierCoverage,
  createCarrier,
  createCarrierContact,
  createCarrierService,
  getCarrier,
  listCarriers,
  removeCarrierContact,
  replaceCarrierCoverage,
  setCarrierActive,
  updateCarrier,
  updateCarrierContact,
  updateCarrierService,
} from "@/services/carriers"
import type {
  CarrierContactBody,
  CarrierCreate,
  CarrierListParams,
  CarrierServiceBody,
  CarrierUpdate,
  CoverageBody,
  CoverageCheckParams,
} from "@/types/shipments"

export const carriersKeys = {
  all: ["carriers"] as const,
  list: (params: CarrierListParams) => ["carriers", "list", params] as const,
  detail: (id: string) => ["carriers", "detail", id] as const,
  covers: (id: string, params: CoverageCheckParams) => ["carriers", "covers", id, params] as const,
}

/** Acceso a transportistas: los usuarios externos (cliente o transportista) no los administran. */
export function useCarrierAccess() {
  const { user, hasPermission } = useAuth()
  const isExternal = user?.user_type === "external"
  const canRead = !isExternal && hasPermission("carriers.read")
  return { canRead, canManage: canRead && hasPermission("carriers.manage") }
}

export function useCarriers(params: CarrierListParams, options: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: carriersKeys.list(params),
    queryFn: ({ signal }) => listCarriers(params, { signal }),
    placeholderData: keepPreviousData,
    enabled: options.enabled ?? true,
  })
}

export function useCarrier(id: string, options: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: carriersKeys.detail(id),
    queryFn: ({ signal }) => getCarrier(id, { signal }),
    enabled: (options.enabled ?? true) && id !== "",
  })
}

/** Opciones de transportistas para selects y filtros (hasta 100). */
export function useCarrierOptions({
  enabled = true,
  onlyActive = false,
}: { enabled?: boolean; onlyActive?: boolean } = {}) {
  const query = useCarriers(
    { page: 1, page_size: 100, is_active: onlyActive ? true : undefined },
    { enabled }
  )
  const carriers = query.data?.items ?? []
  const options = carriers.map((carrier) => ({
    value: carrier.id,
    label: `${carrier.name}${carrier.is_active ? "" : " (inactivo)"}`,
  }))
  return { options, carriers, isLoading: query.isPending && enabled, isError: query.isError }
}

export function useCoverageCheck(
  carrierId: string,
  params: CoverageCheckParams | null,
  options: { enabled?: boolean } = {}
) {
  return useQuery({
    queryKey: carriersKeys.covers(carrierId, params ?? {}),
    queryFn: ({ signal }) => checkCarrierCoverage(carrierId, params ?? {}, { signal }),
    enabled: (options.enabled ?? true) && params !== null,
  })
}

/** Cambios en transportistas: se refrescan también los envíos que muestran su nombre. */
function useInvalidateCarriers() {
  const queryClient = useQueryClient()
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: carriersKeys.all }),
      queryClient.invalidateQueries({ queryKey: ["shipments"] }),
    ])
}

export function useSaveCarrier() {
  const invalidate = useInvalidateCarriers()
  return useMutation({
    mutationFn: ({ id, body }: { id?: string; body: CarrierCreate | CarrierUpdate }) =>
      id ? updateCarrier(id, body as CarrierUpdate) : createCarrier(body as CarrierCreate),
    onSuccess: () => invalidate(),
  })
}

export function useSetCarrierActive() {
  const invalidate = useInvalidateCarriers()
  return useMutation({
    mutationFn: ({ id, active }: { id: string; active: boolean }) => setCarrierActive(id, active),
    onSuccess: () => invalidate(),
  })
}

export function useSaveCarrierService(carrierId: string) {
  const invalidate = useInvalidateCarriers()
  return useMutation({
    mutationFn: ({ serviceId, body }: { serviceId?: string; body: CarrierServiceBody }) =>
      serviceId
        ? updateCarrierService(carrierId, serviceId, body)
        : createCarrierService(carrierId, body),
    onSuccess: () => invalidate(),
  })
}

export function useSaveCarrierContact(carrierId: string) {
  const invalidate = useInvalidateCarriers()
  return useMutation({
    mutationFn: ({ contactId, body }: { contactId?: string; body: CarrierContactBody }) =>
      contactId
        ? updateCarrierContact(carrierId, contactId, body)
        : createCarrierContact(carrierId, body),
    onSuccess: () => invalidate(),
  })
}

export function useRemoveCarrierContact(carrierId: string) {
  const invalidate = useInvalidateCarriers()
  return useMutation({
    mutationFn: (contactId: string) => removeCarrierContact(carrierId, contactId),
    onSuccess: () => invalidate(),
  })
}

export function useReplaceCoverage(carrierId: string) {
  const invalidate = useInvalidateCarriers()
  return useMutation({
    mutationFn: (coverage: CoverageBody[]) => replaceCarrierCoverage(carrierId, coverage),
    onSuccess: () => invalidate(),
  })
}
