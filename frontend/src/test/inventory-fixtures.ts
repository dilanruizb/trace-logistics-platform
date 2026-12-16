/**
 * Constructores de registros de la Etapa 4 (depósitos, recepciones e inventario) con la forma
 * exacta del contrato, para responder desde `mockApi` en las pruebas. No son datos de demo.
 */
import { audit } from "@/test/catalog-fixtures"
import type { Discrepancy } from "@/types/discrepancies"
import type { InventoryBalance, InventoryMovement } from "@/types/inventory"
import type { Location } from "@/types/locations"
import type { Receipt, ReceiptOrder, ReceiptOrderLine } from "@/types/receipts"
import type { Warehouse } from "@/types/warehouses"

export function makeWarehouse(overrides: Partial<Warehouse> = {}): Warehouse {
  return {
    id: "w-1",
    code: "DEP1",
    name: "Depósito Central",
    address: null,
    city: "Rosario",
    province: "Santa Fe",
    country_code: "AR",
    is_active: true,
    settings: { default_receiving_location_id: null, notes: null },
    locations_count: 3,
    ...audit,
    ...overrides,
  }
}

export function makeLocation(overrides: Partial<Location> = {}): Location {
  return {
    id: "loc-1",
    warehouse_id: "w-1",
    warehouse_code: "DEP1",
    parent_id: null,
    location_type: "SPECIAL",
    special_purpose: "RECEIVING",
    code: "REC",
    full_code: "DEP1/REC",
    name: "Muelle de recepción",
    is_storable: true,
    customer_id: null,
    customer_name: null,
    max_units: null,
    max_weight_kg: null,
    max_volume_m3: null,
    inbound_blocked: false,
    outbound_blocked: false,
    is_active: true,
    children_count: 0,
    ...audit,
    ...overrides,
  }
}

export function makeOrderLine(overrides: Partial<ReceiptOrderLine> = {}): ReceiptOrderLine {
  return {
    id: "ol-1",
    product_id: "p-1",
    product_sku: "SKU-001",
    product_name: "Agua mineral 500 ml",
    tracking_type: "NONE",
    expected_quantity: "10.000",
    received_quantity: "0.000",
    accepted_quantity: "0.000",
    damaged_quantity: "0.000",
    overage_quantity: "0.000",
    pending_quantity: "10.000",
    notes: null,
    ...overrides,
  }
}

export function makeReceiptOrder(overrides: Partial<ReceiptOrder> = {}): ReceiptOrder {
  return {
    id: "ro-1",
    number: "REC-000001",
    customer_id: "c-1",
    customer_name: "Distribuidora Norte S.A.",
    warehouse_id: "w-1",
    warehouse_code: "DEP1",
    supplier_name: "Proveedor Uno",
    supplier_reference: "R-123",
    expected_date: "2026-12-20",
    status: "OPEN",
    notes: null,
    lines: [makeOrderLine()],
    receipts_count: 0,
    open_discrepancies_count: 0,
    ...audit,
    ...overrides,
  }
}

export function makeDiscrepancy(overrides: Partial<Discrepancy> = {}): Discrepancy {
  return {
    id: "d-1",
    number: "DIF-000001",
    receipt_order_id: "ro-1",
    receipt_order_number: "REC-000001",
    receipt_id: "r-1",
    receipt_number: "RCP-000001",
    customer_id: "c-1",
    customer_name: "Distribuidora Norte S.A.",
    warehouse_id: "w-1",
    product_id: "p-1",
    product_sku: "SKU-001",
    product_name: "Agua mineral 500 ml",
    lot_id: null,
    lot_code: null,
    serial_id: null,
    serial_number: null,
    discrepancy_type: "DAMAGED",
    quantity: "2.000",
    held_status: "BLOCKED",
    location_id: "loc-1",
    location_code: "DEP1/REC",
    status: "OPEN",
    resolution: null,
    resolution_notes: null,
    resolved_at: null,
    resolved_by: null,
    created_at: "2026-12-10T10:00:00Z",
    ...overrides,
  }
}

export function makeReceipt(overrides: Partial<Receipt> = {}): Receipt {
  return {
    id: "r-1",
    number: "RCP-000001",
    receipt_order_id: "ro-1",
    receipt_order_number: "REC-000001",
    customer_id: "c-1",
    customer_name: "Distribuidora Norte S.A.",
    warehouse_id: "w-1",
    location_id: "loc-1",
    location_code: "DEP1/REC",
    received_at: "2026-12-10T10:00:00Z",
    received_by: { id: "u-1", full_name: "Ana Admin" },
    notes: null,
    lines: [],
    evidences: [],
    discrepancies: [],
    ...audit,
    ...overrides,
  }
}

export function makeBalance(overrides: Partial<InventoryBalance> = {}): InventoryBalance {
  return {
    id: "b-1",
    customer_id: "c-1",
    customer_name: "Distribuidora Norte S.A.",
    product_id: "p-1",
    product_sku: "SKU-001",
    product_name: "Agua mineral 500 ml",
    unit_of_measure: "UNIT",
    warehouse_id: "w-1",
    warehouse_code: "DEP1",
    location_id: "loc-1",
    location_code: "DEP1/A/01",
    lot_id: null,
    lot_code: null,
    lot_expires_on: null,
    serial_id: null,
    serial_number: null,
    stock_status: "AVAILABLE",
    quantity: "10.000",
    reserved_quantity: "2.000",
    available_quantity: "8.000",
    updated_at: "2026-12-10T10:00:00Z",
    ...overrides,
  }
}

export function makeMovement(overrides: Partial<InventoryMovement> = {}): InventoryMovement {
  return {
    id: "m-1",
    number: "MOV-000001",
    movement_type: "ADJUSTMENT",
    customer_id: "c-1",
    customer_name: "Distribuidora Norte S.A.",
    product_id: "p-1",
    product_sku: "SKU-001",
    product_name: "Agua mineral 500 ml",
    lot_id: null,
    lot_code: null,
    serial_id: null,
    serial_number: null,
    quantity: "2.000",
    from_location_id: null,
    from_location_code: null,
    from_status: null,
    to_location_id: "loc-1",
    to_location_code: "DEP1/A/01",
    to_status: "AVAILABLE",
    reason: "Conteo cíclico",
    reference_type: null,
    reference_id: null,
    reference_number: null,
    reverses_movement_id: null,
    reversed_by_movement_id: null,
    created_at: "2026-12-10T10:00:00Z",
    created_by: { id: "u-1", full_name: "Ana Admin" },
    ...overrides,
  }
}
