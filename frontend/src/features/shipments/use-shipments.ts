import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import {
  cancelShipment,
  createPackage,
  createShipment,
  createTrackingEvent,
  getShipment,
  getShipmentByTracking,
  getTracking,
  listShipments,
  markShipmentReady,
  removePackage,
  reopenShipment,
  returnShipment,
  updatePackage,
  updateShipment,
} from "@/services/shipments"
import type {
  PackageBody,
  ShipmentCreate,
  ShipmentListParams,
  ShipmentReturnBody,
  ShipmentUpdate,
  TrackingEventBody,
} from "@/types/shipments"

export const shipmentsKeys = {
  all: ["shipments"] as const,
  list: (params: ShipmentListParams) => ["shipments", "list", params] as const,
  detail: (id: string) => ["shipments", "detail", id] as const,
  tracking: (id: string) => ["shipments", "detail", id, "tracking"] as const,
  byTracking: (code: string) => ["shipments", "by-tracking", code] as const,
}

export function useShipments(params: ShipmentListParams, options: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: shipmentsKeys.list(params),
    queryFn: ({ signal }) => listShipments(params, { signal }),
    placeholderData: keepPreviousData,
    enabled: options.enabled ?? true,
  })
}

export function useShipment(id: string) {
  return useQuery({
    queryKey: shipmentsKeys.detail(id),
    queryFn: ({ signal }) => getShipment(id, { signal }),
  })
}

export function useShipmentByTracking(code: string) {
  return useQuery({
    queryKey: shipmentsKeys.byTracking(code),
    queryFn: ({ signal }) => getShipmentByTracking(code, { signal }),
    enabled: code !== "",
    retry: false,
  })
}

export function useTracking(id: string) {
  return useQuery({
    queryKey: shipmentsKeys.tracking(id),
    queryFn: ({ signal }) => getTracking(id, { signal }),
  })
}

/** Los envíos cambian pedidos (cantidades enviadas), despachos, inventario y seguimiento. */
export function useInvalidateShipments() {
  const queryClient = useQueryClient()
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: shipmentsKeys.all }),
      queryClient.invalidateQueries({ queryKey: ["dispatches"] }),
      queryClient.invalidateQueries({ queryKey: ["orders"] }),
      queryClient.invalidateQueries({ queryKey: ["inventory"] }),
      queryClient.invalidateQueries({ queryKey: ["reservations"] }),
      queryClient.invalidateQueries({ queryKey: ["availability"] }),
    ])
}

export function useCreateShipment(orderId: string) {
  const invalidate = useInvalidateShipments()
  return useMutation({
    mutationFn: (body: ShipmentCreate) => createShipment(orderId, body),
    onSuccess: () => invalidate(),
  })
}

export function useUpdateShipment(id: string) {
  const invalidate = useInvalidateShipments()
  return useMutation({
    mutationFn: (body: ShipmentUpdate) => updateShipment(id, body),
    onSuccess: () => invalidate(),
  })
}

export type ShipmentAction = "mark-ready" | "reopen"

export function useShipmentAction() {
  const invalidate = useInvalidateShipments()
  return useMutation({
    mutationFn: ({ id, action }: { id: string; action: ShipmentAction }) =>
      action === "mark-ready" ? markShipmentReady(id) : reopenShipment(id),
    onSuccess: () => invalidate(),
  })
}

export function useCancelShipment() {
  const invalidate = useInvalidateShipments()
  return useMutation({
    mutationFn: ({ id, reason }: { id: string; reason: string }) => cancelShipment(id, reason),
    onSuccess: () => invalidate(),
  })
}

export function useReturnShipment(id: string) {
  const invalidate = useInvalidateShipments()
  return useMutation({
    mutationFn: (body: ShipmentReturnBody) => returnShipment(id, body),
    onSuccess: () => invalidate(),
  })
}

export function useSavePackage(shipmentId: string) {
  const invalidate = useInvalidateShipments()
  return useMutation({
    mutationFn: ({ packageId, body }: { packageId?: string; body: PackageBody }) =>
      packageId ? updatePackage(shipmentId, packageId, body) : createPackage(shipmentId, body),
    onSuccess: () => invalidate(),
  })
}

export function useRemovePackage(shipmentId: string) {
  const invalidate = useInvalidateShipments()
  return useMutation({
    mutationFn: (packageId: string) => removePackage(shipmentId, packageId),
    onSuccess: () => invalidate(),
  })
}

export function useCreateTrackingEvent(shipmentId: string) {
  const invalidate = useInvalidateShipments()
  return useMutation({
    mutationFn: (body: TrackingEventBody) => createTrackingEvent(shipmentId, body),
    onSuccess: () => invalidate(),
  })
}
