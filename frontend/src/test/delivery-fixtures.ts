/**
 * Constructores de registros de la Etapa 7 (entregas) con la forma del contrato, para responder
 * desde `mockApi` en las pruebas. No son datos de demo: la app nunca los usa.
 */
import type { Delivery, DeliveryAttempt, DeliveryEvidence, DeliveryItem } from "@/types/deliveries"

export function makeDeliveryItem(overrides: Partial<DeliveryItem> = {}): DeliveryItem {
  return {
    id: "si-1",
    package_number: "BUL-000001",
    product_sku: "SKU-001",
    product_name: "Agua mineral 500 ml",
    lot_code: null,
    serial_number: null,
    quantity: "10.000",
    delivered_quantity: "0.000",
    returned_quantity: "0.000",
    pending_quantity: "10.000",
    ...overrides,
  }
}

export function makeDeliveryEvidence(overrides: Partial<DeliveryEvidence> = {}): DeliveryEvidence {
  return {
    id: "ev-1",
    evidence_type: "PHOTO",
    file_name: "entrega.jpg",
    content_type: "image/jpeg",
    size_bytes: 20480,
    sha256: "a".repeat(64),
    description: null,
    captured_at: "2026-12-12T15:00:00Z",
    declared_location: null,
    uploaded_by: { id: "u-1", full_name: "Ana Admin" },
    uploaded_at: "2026-12-12T15:01:00Z",
    voided: false,
    voided_at: null,
    void_reason: null,
    ...overrides,
  }
}

export function makeAttempt(overrides: Partial<DeliveryAttempt> = {}): DeliveryAttempt {
  return {
    id: "at-1",
    number: "INT-000001",
    attempt_number: 1,
    shipment: { id: "sh-1", number: "ENV-000001" },
    result: "FAILED",
    attempted_at: "2026-12-12T15:00:00Z",
    receiver_name: null,
    receiver_document: null,
    receiver_relationship: null,
    failure_reason: "ABSENT",
    notes: null,
    delivery_address: null,
    declared_location: null,
    recorded_by: { id: "u-1", full_name: "Ana Admin" },
    recorded_by_carrier_user: false,
    items: [],
    evidences: [],
    created_at: "2026-12-12T15:01:00Z",
    ...overrides,
  }
}

export function makeDelivery(overrides: Partial<Delivery> = {}): Delivery {
  return {
    shipment: {
      id: "sh-1",
      number: "ENV-000001",
      tracking_code: "TRC7K3M9PQ2X",
      status: "OUT_FOR_DELIVERY",
    },
    items: [makeDeliveryItem()],
    attempts_used: 0,
    max_attempts: 3,
    can_record: true,
    can_reschedule: false,
    scheduled_for: null,
    attempts: [],
    ...overrides,
  }
}
