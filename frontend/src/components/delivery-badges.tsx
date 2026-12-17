import { ShipmentStatusBadge } from "@/components/shipment-badges"
import { ToneBadge, type BadgeTone } from "@/components/status-badge"
import { DELIVERY_RESULT_LABELS } from "@/lib/delivery-labels"
import type { DeliveryResult } from "@/types/deliveries"
import type { ShipmentStatus } from "@/types/shipments"

const RESULT_TONES: Record<DeliveryResult, BadgeTone> = {
  DELIVERED: "success",
  PARTIAL: "warning",
  FAILED: "danger",
}

export function DeliveryResultBadge({ result }: { result: DeliveryResult }) {
  return (
    <ToneBadge tone={RESULT_TONES[result] ?? "neutral"}>
      {DELIVERY_RESULT_LABELS[result] ?? result}
    </ToneBadge>
  )
}

/**
 * Estado del envío para la UI de entregas: un envío en `FAILED_DELIVERY` con algo ya entregado
 * se muestra como «Entrega parcial» (el contrato no define un estado nuevo).
 */
export function DeliveryStatusBadge({
  status,
  deliveredQuantity,
}: {
  status: ShipmentStatus
  deliveredQuantity?: string | null
}) {
  if (status === "FAILED_DELIVERY" && Number(deliveredQuantity ?? 0) > 0) {
    return <ToneBadge tone="warning">Entrega parcial</ToneBadge>
  }
  return <ShipmentStatusBadge status={status} />
}
