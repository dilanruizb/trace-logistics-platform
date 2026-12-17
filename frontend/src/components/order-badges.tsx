import { ToneBadge, type BadgeTone } from "@/components/status-badge"
import {
  APPROVAL_DECISION_LABELS,
  ORDER_STATUS_LABELS,
  PICKING_LINE_STATUS_LABELS,
  PICKING_STATUS_LABELS,
  PRIORITY_LABELS,
  REQUEST_STATUS_LABELS,
} from "@/lib/order-labels"
import type { OrderStatus } from "@/types/orders"
import type { PickingLineStatus, PickingStatus } from "@/types/picking"
import type { ApprovalDecision, Priority, RequestStatus } from "@/types/requests"

const REQUEST_TONES: Record<RequestStatus, BadgeTone> = {
  DRAFT: "neutral",
  SUBMITTED: "warning",
  APPROVED: "info",
  CONVERTED: "success",
  REJECTED: "danger",
  CANCELLED: "neutral",
}

export function RequestStatusBadge({ status }: { status: RequestStatus }) {
  return (
    <ToneBadge tone={REQUEST_TONES[status] ?? "neutral"}>
      {REQUEST_STATUS_LABELS[status] ?? status}
    </ToneBadge>
  )
}

const PRIORITY_TONES: Record<Priority, BadgeTone> = {
  LOW: "neutral",
  NORMAL: "info",
  HIGH: "warning",
  URGENT: "danger",
}

export function PriorityBadge({ priority }: { priority: Priority }) {
  return (
    <ToneBadge tone={PRIORITY_TONES[priority] ?? "neutral"}>
      {PRIORITY_LABELS[priority] ?? priority}
    </ToneBadge>
  )
}

const DECISION_TONES: Record<ApprovalDecision, BadgeTone> = {
  APPROVED: "success",
  REJECTED: "danger",
  AUTO_APPROVED: "info",
}

export function ApprovalDecisionBadge({ decision }: { decision: ApprovalDecision }) {
  return (
    <ToneBadge tone={DECISION_TONES[decision] ?? "neutral"}>
      {APPROVAL_DECISION_LABELS[decision] ?? decision}
    </ToneBadge>
  )
}

const ORDER_TONES: Record<OrderStatus, BadgeTone> = {
  BACKORDERED: "danger",
  PARTIALLY_RESERVED: "warning",
  RESERVED: "info",
  IN_PICKING: "info",
  PARTIALLY_PICKED: "warning",
  PICKED: "success",
  PARTIALLY_SHIPPED: "info",
  SHIPPED: "success",
  CANCELLED: "neutral",
}

export function OrderStatusBadge({ status }: { status: OrderStatus }) {
  return (
    <ToneBadge tone={ORDER_TONES[status] ?? "neutral"}>
      {ORDER_STATUS_LABELS[status] ?? status}
    </ToneBadge>
  )
}

const PICKING_TONES: Record<PickingStatus, BadgeTone> = {
  PENDING: "neutral",
  IN_PROGRESS: "info",
  COMPLETED: "success",
  CANCELLED: "danger",
}

export function PickingStatusBadge({ status }: { status: PickingStatus }) {
  return (
    <ToneBadge tone={PICKING_TONES[status] ?? "neutral"}>
      {PICKING_STATUS_LABELS[status] ?? status}
    </ToneBadge>
  )
}

const PICKING_LINE_TONES: Record<PickingLineStatus, BadgeTone> = {
  PENDING: "neutral",
  PICKED: "success",
  SHORT: "danger",
  PARTIAL: "warning",
  CANCELLED: "neutral",
}

export function PickingLineStatusBadge({ status }: { status: PickingLineStatus }) {
  return (
    <ToneBadge tone={PICKING_LINE_TONES[status] ?? "neutral"}>
      {PICKING_LINE_STATUS_LABELS[status] ?? status}
    </ToneBadge>
  )
}
