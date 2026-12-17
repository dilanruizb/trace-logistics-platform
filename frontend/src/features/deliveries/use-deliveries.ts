import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import {
  getDelivery,
  recordDeliveryAttempt,
  rescheduleDelivery,
  voidDeliveryEvidence,
} from "@/services/deliveries"
import type { AttemptData, AttemptEvidenceFile, RescheduleBody } from "@/types/deliveries"

/** Cuelga de `["shipments", ...]`: cualquier invalidación de envíos refresca también la entrega. */
export const deliveryKeys = {
  detail: (shipmentId: string) => ["shipments", "detail", shipmentId, "delivery"] as const,
}

export function useDelivery(shipmentId: string, options: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: deliveryKeys.detail(shipmentId),
    queryFn: ({ signal }) => getDelivery(shipmentId, { signal }),
    enabled: options.enabled ?? true,
  })
}

/** Una entrega cambia envíos, seguimiento, pedidos (cantidades) e inventario (devoluciones). */
export function useInvalidateDeliveries() {
  const queryClient = useQueryClient()
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: ["shipments"] }),
      queryClient.invalidateQueries({ queryKey: ["dispatches"] }),
      queryClient.invalidateQueries({ queryKey: ["orders"] }),
    ])
}

export interface RecordAttemptVariables {
  data: Omit<AttemptData, "evidences">
  evidences: AttemptEvidenceFile[]
  idempotencyKey: string
}

export function useRecordAttempt(shipmentId: string) {
  const invalidate = useInvalidateDeliveries()
  return useMutation({
    mutationFn: ({ data, evidences, idempotencyKey }: RecordAttemptVariables) =>
      recordDeliveryAttempt(shipmentId, data, evidences, idempotencyKey),
    onSuccess: () => invalidate(),
  })
}

export function useReschedule(shipmentId: string) {
  const invalidate = useInvalidateDeliveries()
  return useMutation({
    mutationFn: (body: RescheduleBody) => rescheduleDelivery(shipmentId, body),
    onSuccess: () => invalidate(),
  })
}

export function useVoidEvidence() {
  const invalidate = useInvalidateDeliveries()
  return useMutation({
    mutationFn: ({
      attemptId,
      evidenceId,
      reason,
    }: {
      attemptId: string
      evidenceId: string
      reason: string
    }) => voidDeliveryEvidence(attemptId, evidenceId, reason),
    onSuccess: () => invalidate(),
  })
}
