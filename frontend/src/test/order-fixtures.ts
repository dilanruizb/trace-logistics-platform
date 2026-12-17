/**
 * Constructores de registros de la Etapa 5 (solicitudes, aprobaciones, pedidos y picking) con la
 * forma exacta del contrato, para responder desde `mockApi` en las pruebas. No son datos de demo.
 */
import { audit } from "@/test/catalog-fixtures"
import type { DispatchReadiness, Order, OrderLine, ProductAvailability } from "@/types/orders"
import type { PickingDifference, PickingLine, PickingOrder } from "@/types/picking"
import type { Approval, ApprovalPolicy, OperationRequest, RequestLine } from "@/types/requests"

export function makeRequestLine(overrides: Partial<RequestLine> = {}): RequestLine {
  return {
    id: "rl-1",
    product_id: "p-1",
    product_sku: "SKU-001",
    product_name: "Agua mineral 500 ml",
    unit_of_measure: "UNIT",
    tracking_type: "NONE",
    lot_id: null,
    lot_code: null,
    quantity: "10.000",
    notes: null,
    ...overrides,
  }
}

export function makeApproval(overrides: Partial<Approval> = {}): Approval {
  return {
    id: "ap-1",
    request_id: "r-1",
    request_version: 1,
    approver: { id: "u-2", full_name: "Sergio Supervisor" },
    decision: "APPROVED",
    notes: null,
    rejection_reason: null,
    decided_at: "2026-12-03T10:00:00Z",
    counts: true,
    ...overrides,
  }
}

export function makeRequest(overrides: Partial<OperationRequest> = {}): OperationRequest {
  return {
    id: "r-1",
    number: "SOL-000001",
    customer_id: "c-1",
    customer_name: "Distribuidora Norte S.A.",
    request_type: "DISPATCH",
    warehouse_id: "w-1",
    warehouse_code: "DEP1",
    priority: "NORMAL",
    required_date: null,
    status: "DRAFT",
    version: 1,
    requested_by: { id: "u-9", full_name: "Carla Cliente" },
    submitted_at: null,
    destination: {
      recipient_name: "Kiosco Centro",
      address: "San Martín 100",
      city: "Rosario",
      province: "Santa Fe",
      postal_code: "2000",
      country_code: "AR",
      phone: null,
      email: null,
    },
    supplier_name: null,
    notes: null,
    lines: [makeRequestLine()],
    attachments: [],
    approvals: [],
    required_approvals: 1,
    self_approval_allowed: false,
    order_id: null,
    order_number: null,
    receipt_order_id: null,
    receipt_order_number: null,
    cancelled_reason: null,
    rejection_reason: null,
    ...audit,
    ...overrides,
  }
}

export function makeAvailability(
  overrides: Partial<ProductAvailability> = {}
): ProductAvailability {
  return {
    product_id: "p-1",
    product_sku: "SKU-001",
    product_name: "Agua mineral 500 ml",
    unit_of_measure: "UNIT",
    available_quantity: "5.000",
    excluded_outbound_blocked: "0.000",
    excluded_expired: "0.000",
    excluded_not_active_lot: "0.000",
    excluded_dispatch_staging: "0.000",
    lots: [],
    ...overrides,
  }
}

export function makeOrderLine(overrides: Partial<OrderLine> = {}): OrderLine {
  return {
    id: "ol-1",
    product_id: "p-1",
    product_sku: "SKU-001",
    product_name: "Agua mineral 500 ml",
    unit_of_measure: "UNIT",
    tracking_type: "NONE",
    lot_id: null,
    lot_code: null,
    requested_quantity: "10.000",
    approved_quantity: "10.000",
    reserved_quantity: "10.000",
    picked_quantity: "0.000",
    shipped_quantity: "0.000",
    returned_quantity: "0.000",
    short_quantity: "0.000",
    pending_quantity: "10.000",
    reservation_id: "res-1",
    ...overrides,
  }
}

export function makeOrder(overrides: Partial<Order> = {}): Order {
  return {
    id: "o-1",
    number: "PED-000001",
    request_id: "r-1",
    request_number: "SOL-000001",
    customer_id: "c-1",
    customer_name: "Distribuidora Norte S.A.",
    order_type: "DISPATCH",
    warehouse_id: "w-1",
    warehouse_code: "DEP1",
    priority: "NORMAL",
    required_date: null,
    destination: null,
    status: "RESERVED",
    notes: null,
    lines: [makeOrderLine()],
    picking_orders: [],
    shipments: [],
    ready_for_dispatch: false,
    cancelled_reason: null,
    ...audit,
    ...overrides,
  }
}

export function makeReadiness(overrides: Partial<DispatchReadiness> = {}): DispatchReadiness {
  return {
    ready: false,
    checks: [
      { code: "not_cancelled", ok: true, message: "El pedido no está cancelado." },
      { code: "picked", ok: false, message: "El pedido todavía no está preparado." },
    ],
    ...overrides,
  }
}

export function makePickingLine(overrides: Partial<PickingLine> = {}): PickingLine {
  return {
    id: "pl-1",
    order_line_id: "ol-1",
    product_id: "p-1",
    product_sku: "SKU-001",
    product_name: "Agua mineral 500 ml",
    unit_of_measure: "UNIT",
    lot_id: null,
    lot_code: null,
    lot_expires_on: null,
    serial_id: null,
    serial_number: null,
    from_location_id: "loc-2",
    from_location_code: "DEP1/A/01/03",
    quantity_to_pick: "10.000",
    picked_quantity: "0.000",
    short_quantity: "0.000",
    status: "PENDING",
    difference_reason: null,
    difference_notes: null,
    picked_by: null,
    picked_at: null,
    sequence: 1,
    ...overrides,
  }
}

export function makePickingOrder(overrides: Partial<PickingOrder> = {}): PickingOrder {
  return {
    id: "pk-1",
    number: "PICK-000001",
    order_id: "o-1",
    order_number: "PED-000001",
    customer_id: "c-1",
    customer_name: "Distribuidora Norte S.A.",
    warehouse_id: "w-1",
    warehouse_code: "DEP1",
    staging_location_id: "loc-d",
    staging_location_code: "DEP1/DESP",
    status: "IN_PROGRESS",
    assigned_to: null,
    started_at: "2026-12-04T09:00:00Z",
    completed_at: null,
    cancelled_reason: null,
    lines: [makePickingLine()],
    ...audit,
    ...overrides,
  }
}

export function makePickingDifference(
  overrides: Partial<PickingDifference> = {}
): PickingDifference {
  return {
    id: "dpk-1",
    picking_order_id: "pk-1",
    picking_number: "PICK-000001",
    order_id: "o-1",
    order_number: "PED-000001",
    product_id: "p-1",
    product_sku: "SKU-001",
    product_name: "Agua mineral 500 ml",
    lot_id: null,
    lot_code: null,
    serial_id: null,
    serial_number: null,
    location_id: "loc-2",
    location_code: "DEP1/A/01/03",
    expected_quantity: "10.000",
    picked_quantity: "7.000",
    missing_quantity: "3.000",
    reason: "DAMAGED",
    notes: null,
    reported_by: { id: "u-5", full_name: "Pablo Picker" },
    reported_at: "2026-12-04T10:00:00Z",
    reviewed: false,
    reviewed_by: null,
    reviewed_at: null,
    review_notes: null,
    ...overrides,
  }
}

export function makeApprovalPolicy(overrides: Partial<ApprovalPolicy> = {}): ApprovalPolicy {
  return {
    id: "pol-1",
    customer_id: null,
    customer_name: null,
    request_type: null,
    requires_approval: true,
    required_approvals: 1,
    allow_self_approval: false,
    is_active: true,
    ...audit,
    ...overrides,
  }
}
