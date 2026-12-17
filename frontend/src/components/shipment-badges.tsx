import { ToneBadge, type BadgeTone } from "@/components/status-badge"
import { DISPATCH_STATUS_LABELS, SHIPMENT_STATUS_LABELS } from "@/lib/shipment-labels"
import type { DispatchStatus, ShipmentStatus } from "@/types/shipments"

const SHIPMENT_TONES: Record<ShipmentStatus, BadgeTone> = {
  PENDING: "neutral",
  READY: "info",
  DISPATCHED: "info",
  IN_TRANSIT: "info",
  OUT_FOR_DELIVERY: "warning",
  DELIVERED: "success",
  FAILED_DELIVERY: "danger",
  RETURNED: "warning",
  CANCELLED: "neutral",
}

export function ShipmentStatusBadge({ status }: { status: ShipmentStatus }) {
  return (
    <ToneBadge tone={SHIPMENT_TONES[status] ?? "neutral"}>
      {SHIPMENT_STATUS_LABELS[status] ?? status}
    </ToneBadge>
  )
}

const DISPATCH_TONES: Record<DispatchStatus, BadgeTone> = {
  OPEN: "warning",
  CONFIRMED: "success",
  CANCELLED: "neutral",
}

export function DispatchStatusBadge({ status }: { status: DispatchStatus }) {
  return (
    <ToneBadge tone={DISPATCH_TONES[status] ?? "neutral"}>
      {DISPATCH_STATUS_LABELS[status] ?? status}
    </ToneBadge>
  )
}
