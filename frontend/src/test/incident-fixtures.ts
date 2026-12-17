/**
 * Constructores de registros de la Etapa 8 (incidencias) con la forma del contrato, para responder
 * desde `mockApi` en las pruebas. No son datos de demo: la app nunca los usa.
 */
import type {
  IncidentComment,
  IncidentDetail,
  IncidentEvent,
  IncidentEvidence,
  IncidentResolution,
  IncidentSummary,
  IncidentType,
} from "@/types/incidents"

export function makeIncidentType(overrides: Partial<IncidentType> = {}): IncidentType {
  return {
    id: "it-1",
    code: "SHORTAGE",
    name: "Faltantes",
    description: "Falta mercadería respecto de lo esperado.",
    default_priority: "NORMAL",
    requires_closure_approval: false,
    is_system: true,
    is_active: true,
    ...overrides,
  }
}

export function makeIncident(overrides: Partial<IncidentDetail> = {}): IncidentDetail {
  return {
    id: "inc-1",
    number: "INC-000001",
    title: "Faltan 3 cajas en el pedido",
    description: "Al abrir el pallet faltaban tres cajas.",
    type: { id: "it-1", code: "SHORTAGE", name: "Faltantes" },
    customer_id: "c-1",
    customer_name: "Distribuidora Norte S.A.",
    warehouse_id: null,
    warehouse_code: null,
    priority: "NORMAL",
    status: "OPEN",
    occurred_at: "2026-12-10T09:00:00Z",
    reporter: { id: "u-3", full_name: "Rosa Reporta" },
    reporter_is_customer: false,
    assignee: null,
    related: { type: "ORDER", id: "o-1", number: "PED-000001", label: null },
    product_id: null,
    lot_id: null,
    serial_id: null,
    quantity: null,
    resolved_at: null,
    closed_at: null,
    reopened_count: 0,
    created_at: "2026-12-10T10:00:00Z",
    updated_at: "2026-12-10T10:00:00Z",
    evidences: [],
    resolutions: [],
    comments_count: 0,
    available_actions: [],
    ...overrides,
  }
}

export function makeIncidentEvidence(overrides: Partial<IncidentEvidence> = {}): IncidentEvidence {
  return {
    id: "ie-1",
    evidence_type: "PHOTO",
    file_name: "caja.jpg",
    content_type: "image/jpeg",
    size_bytes: 2048,
    sha256: "a".repeat(64),
    description: null,
    uploaded_by: { id: "u-3", full_name: "Rosa Reporta" },
    uploaded_at: "2026-12-10T10:05:00Z",
    voided: false,
    voided_at: null,
    void_reason: null,
    ...overrides,
  }
}

export function makeIncidentResolution(
  overrides: Partial<IncidentResolution> = {}
): IncidentResolution {
  return {
    id: "ir-1",
    cause: "Error de conteo en origen",
    corrective_action: "Se repuso la mercadería",
    result: "COMPENSATED",
    notes: null,
    compensation_reference_type: null,
    compensation_reference_id: null,
    resolved_by: { id: "u-2", full_name: "Sergio Supervisor" },
    resolved_at: "2026-12-11T10:00:00Z",
    closure: null,
    ...overrides,
  }
}

export function makeIncidentEvent(overrides: Partial<IncidentEvent> = {}): IncidentEvent {
  return {
    id: "ev-1",
    event_type: "CREATED",
    from_status: null,
    to_status: "OPEN",
    actor: { id: "u-3", full_name: "Rosa Reporta" },
    is_internal: false,
    data: null,
    created_at: "2026-12-10T10:00:00Z",
    ...overrides,
  }
}

export function makeIncidentComment(overrides: Partial<IncidentComment> = {}): IncidentComment {
  return {
    id: "cm-1",
    author: { id: "u-3", full_name: "Rosa Reporta" },
    body: "Confirmo el faltante.",
    is_internal: false,
    created_at: "2026-12-10T11:00:00Z",
    ...overrides,
  }
}

export function makeSummary(overrides: Partial<IncidentSummary> = {}): IncidentSummary {
  return {
    total: 3,
    by_status: { OPEN: 2, RESOLVED: 1 },
    by_priority: { NORMAL: 2, CRITICAL: 1 },
    ...overrides,
  }
}
