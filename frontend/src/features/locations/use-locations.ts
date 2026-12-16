import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { warehousesKeys } from "@/features/warehouses/use-warehouses"
import {
  createLocation,
  getLocation,
  listLocations,
  setLocationActive,
  updateLocation,
} from "@/services/locations"
import type {
  Location,
  LocationBlockDirection,
  LocationCreate,
  LocationListParams,
  LocationUpdate,
} from "@/types/locations"

export const locationsKeys = {
  all: ["locations"] as const,
  list: (params: LocationListParams) => ["locations", "list", params] as const,
  detail: (id: string) => ["locations", "detail", id] as const,
}

export function useLocation(id: string | null | undefined) {
  return useQuery({
    queryKey: locationsKeys.detail(id ?? ""),
    queryFn: ({ signal }) => getLocation(id ?? "", { signal }),
    enabled: Boolean(id),
  })
}

export function useLocations(params: LocationListParams, options: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: locationsKeys.list(params),
    queryFn: ({ signal }) => listLocations(params, { signal }),
    placeholderData: keepPreviousData,
    enabled: options.enabled ?? true,
  })
}

/** Invalida ubicaciones y depósitos (cantidad de ubicaciones y árbol). */
function useInvalidateLocations() {
  const queryClient = useQueryClient()
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: locationsKeys.all }),
      queryClient.invalidateQueries({ queryKey: warehousesKeys.all }),
    ])
}

export function useSaveLocation() {
  const invalidate = useInvalidateLocations()
  return useMutation({
    mutationFn: ({ id, body }: { id?: string; body: LocationCreate | LocationUpdate }) =>
      id ? updateLocation(id, body as LocationUpdate) : createLocation(body as LocationCreate),
    onSuccess: () => invalidate(),
  })
}

export function useSetLocationActive() {
  const invalidate = useInvalidateLocations()
  return useMutation({
    mutationFn: ({ id, active }: { id: string; active: boolean }) => setLocationActive(id, active),
    onSuccess: () => invalidate(),
  })
}

/** Bloquea o desbloquea una ubicación en un sentido (`inbound_blocked` u `outbound_blocked`). */
export function useSetLocationBlocked() {
  const invalidate = useInvalidateLocations()
  return useMutation({
    mutationFn: ({
      id,
      direction,
      blocked,
    }: {
      id: string
      direction: LocationBlockDirection
      blocked: boolean
    }) =>
      updateLocation(
        id,
        direction === "inbound" ? { inbound_blocked: blocked } : { outbound_blocked: blocked }
      ),
    onSuccess: () => invalidate(),
  })
}

export function locationLabel(location: Pick<Location, "full_code" | "name">): string {
  return location.name ? `${location.full_code} — ${location.name}` : location.full_code
}

/** Sufijo de las opciones de ubicación según su bloqueo por sentido. */
export function locationBlockSuffix(
  location: Pick<Location, "inbound_blocked" | "outbound_blocked">
): string {
  if (location.inbound_blocked && location.outbound_blocked) return " (bloqueada entrada y salida)"
  if (location.inbound_blocked) return " (bloqueada para entrada)"
  if (location.outbound_blocked) return " (bloqueada para salida)"
  return ""
}

/**
 * Opciones de ubicaciones de un depósito para selects (hasta 100). `storableOnly` deja solo las
 * que admiten existencias; `onlyOperable` (destinos de ingreso: recepción, reubicación,
 * transferencias) además descarta las inactivas y las bloqueadas para entrada. Las bloqueadas
 * solo para salida sí admiten ingresos y se muestran con su aclaración.
 */
export function useLocationOptions({
  warehouseId,
  storableOnly = false,
  onlyOperable = false,
  enabled = true,
}: {
  warehouseId: string | undefined
  storableOnly?: boolean
  onlyOperable?: boolean
  enabled?: boolean
}) {
  const active = enabled && Boolean(warehouseId)
  const query = useLocations(
    {
      page: 1,
      page_size: 100,
      warehouse_id: warehouseId,
      storable_only: storableOnly || undefined,
      is_active: onlyOperable ? true : undefined,
    },
    { enabled: active }
  )
  const locations = (query.data?.items ?? []).filter(
    (location) => !onlyOperable || !location.inbound_blocked
  )
  const options = locations.map((location) => ({
    value: location.id,
    label: `${locationLabel(location)}${locationBlockSuffix(location)}${
      location.is_active ? "" : " (inactiva)"
    }`,
  }))
  return {
    options,
    locations,
    isLoading: query.isPending && active,
    isError: query.isError,
    truncated: (query.data?.total ?? 0) > (query.data?.items.length ?? 0),
  }
}
