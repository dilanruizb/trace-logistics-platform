import { keepPreviousData, useMutation, useQuery } from "@tanstack/react-query"
import { useQueryClient } from "@tanstack/react-query"

import { useInvalidateShipments } from "@/features/shipments/use-shipments"
import {
  addDispatchShipments,
  cancelDispatch,
  confirmDispatch,
  createDispatch,
  getDispatch,
  getDispatchManifest,
  listDispatches,
  removeDispatchShipment,
  uploadDispatchDocument,
} from "@/services/shipments"
import type {
  DispatchConfirmBody,
  DispatchCreate,
  DispatchDocumentType,
  DispatchListParams,
} from "@/types/shipments"

export const dispatchesKeys = {
  all: ["dispatches"] as const,
  list: (params: DispatchListParams) => ["dispatches", "list", params] as const,
  detail: (id: string) => ["dispatches", "detail", id] as const,
  manifest: (id: string) => ["dispatches", "detail", id, "manifest"] as const,
}

export function useDispatches(params: DispatchListParams) {
  return useQuery({
    queryKey: dispatchesKeys.list(params),
    queryFn: ({ signal }) => listDispatches(params, { signal }),
    placeholderData: keepPreviousData,
  })
}

export function useDispatch(id: string) {
  return useQuery({
    queryKey: dispatchesKeys.detail(id),
    queryFn: ({ signal }) => getDispatch(id, { signal }),
  })
}

export function useDispatchManifest(id: string) {
  return useQuery({
    queryKey: dispatchesKeys.manifest(id),
    queryFn: ({ signal }) => getDispatchManifest(id, { signal }),
  })
}

/** Un despacho mueve envíos, pedidos e inventario. */
function useInvalidateDispatches() {
  const queryClient = useQueryClient()
  const invalidateShipments = useInvalidateShipments()
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: dispatchesKeys.all }),
      invalidateShipments(),
    ])
}

export function useCreateDispatch() {
  const invalidate = useInvalidateDispatches()
  return useMutation({
    mutationFn: (body: DispatchCreate) => createDispatch(body),
    onSuccess: () => invalidate(),
  })
}

export function useAddDispatchShipments(id: string) {
  const invalidate = useInvalidateDispatches()
  return useMutation({
    mutationFn: (shipmentIds: string[]) => addDispatchShipments(id, shipmentIds),
    onSuccess: () => invalidate(),
  })
}

export function useRemoveDispatchShipment(id: string) {
  const invalidate = useInvalidateDispatches()
  return useMutation({
    mutationFn: (shipmentId: string) => removeDispatchShipment(id, shipmentId),
    onSuccess: () => invalidate(),
  })
}

export function useConfirmDispatch(id: string) {
  const invalidate = useInvalidateDispatches()
  return useMutation({
    mutationFn: (body: DispatchConfirmBody) => confirmDispatch(id, body),
    onSuccess: () => invalidate(),
  })
}

export function useCancelDispatch() {
  const invalidate = useInvalidateDispatches()
  return useMutation({
    mutationFn: ({ id, reason }: { id: string; reason: string }) => cancelDispatch(id, reason),
    onSuccess: () => invalidate(),
  })
}

export function useUploadDispatchDocument(id: string) {
  const invalidate = useInvalidateDispatches()
  return useMutation({
    mutationFn: (v: {
      file: File
      documentType: DispatchDocumentType
      description: string | null
    }) => uploadDispatchDocument(id, v.file, v.documentType, v.description),
    onSuccess: () => invalidate(),
  })
}
