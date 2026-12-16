import { ToneBadge, type BadgeTone } from "@/components/status-badge"
import {
  DISCREPANCY_STATUS_LABELS,
  DISCREPANCY_TYPE_LABELS,
  MOVEMENT_TYPE_LABELS,
  RECEIPT_ORDER_STATUS_LABELS,
  RESERVATION_STATUS_LABELS,
  STOCK_STATUS_LABELS,
  TRANSFER_STATUS_LABELS,
} from "@/lib/inventory-labels"
import type { DiscrepancyStatus, DiscrepancyType } from "@/types/discrepancies"
import type { MovementType, StockStatus } from "@/types/inventory"
import type { ReceiptOrderStatus } from "@/types/receipts"
import type { ReservationStatus } from "@/types/reservations"
import type { TransferStatus } from "@/types/transfers"

const STOCK_TONES: Record<StockStatus, BadgeTone> = {
  AVAILABLE: "success",
  BLOCKED: "danger",
  INSPECTION: "warning",
  IN_TRANSIT: "info",
}

export function StockStatusBadge({ status }: { status: StockStatus }) {
  return <ToneBadge tone={STOCK_TONES[status]}>{STOCK_STATUS_LABELS[status]}</ToneBadge>
}

const ORDER_TONES: Record<ReceiptOrderStatus, BadgeTone> = {
  OPEN: "info",
  PARTIALLY_RECEIVED: "warning",
  RECEIVED: "success",
  CLOSED: "neutral",
  CANCELLED: "danger",
}

export function ReceiptOrderStatusBadge({ status }: { status: ReceiptOrderStatus }) {
  return <ToneBadge tone={ORDER_TONES[status]}>{RECEIPT_ORDER_STATUS_LABELS[status]}</ToneBadge>
}

export function DiscrepancyStatusBadge({ status }: { status: DiscrepancyStatus }) {
  return (
    <ToneBadge tone={status === "OPEN" ? "warning" : "success"}>
      {DISCREPANCY_STATUS_LABELS[status]}
    </ToneBadge>
  )
}

const DISCREPANCY_TONES: Record<DiscrepancyType, BadgeTone> = {
  SHORTAGE: "neutral",
  OVERAGE: "info",
  DAMAGED: "danger",
  UNEXPECTED_PRODUCT: "warning",
}

export function DiscrepancyTypeBadge({ type }: { type: DiscrepancyType }) {
  return <ToneBadge tone={DISCREPANCY_TONES[type]}>{DISCREPANCY_TYPE_LABELS[type]}</ToneBadge>
}

const TRANSFER_TONES: Record<TransferStatus, BadgeTone> = {
  IN_TRANSIT: "info",
  RECEIVED: "success",
  CANCELLED: "neutral",
}

export function TransferStatusBadge({ status }: { status: TransferStatus }) {
  return <ToneBadge tone={TRANSFER_TONES[status]}>{TRANSFER_STATUS_LABELS[status]}</ToneBadge>
}

const RESERVATION_TONES: Record<ReservationStatus, BadgeTone> = {
  ACTIVE: "info",
  RELEASED: "neutral",
  CONSUMED: "success",
}

export function ReservationStatusBadge({ status }: { status: ReservationStatus }) {
  return <ToneBadge tone={RESERVATION_TONES[status]}>{RESERVATION_STATUS_LABELS[status]}</ToneBadge>
}

const MOVEMENT_TONES: Record<MovementType, BadgeTone> = {
  RECEIPT: "success",
  ISSUE: "danger",
  ADJUSTMENT: "warning",
  RELOCATION: "neutral",
  STATUS_CHANGE: "neutral",
  TRANSFER_OUT: "info",
  TRANSFER_IN: "info",
  REVERSAL: "warning",
}

export function MovementTypeBadge({ type }: { type: MovementType }) {
  return <ToneBadge tone={MOVEMENT_TONES[type]}>{MOVEMENT_TYPE_LABELS[type]}</ToneBadge>
}
