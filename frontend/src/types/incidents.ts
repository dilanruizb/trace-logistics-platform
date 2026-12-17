/**
 * Contratos de incidencias (Etapa 8: `/incidents`, `/incident-types`).
 * Ver `docs/etapa8-incidencias-contrato.md`. Cantidades como string decimal.
 * Verificado contra backend/app/modules/incidents (schemas.py y services.py).
 */
import type { PageParams } from "@/types/api"
import type { UserRef } from "@/types/common"

export const INCIDENT_STATUSES = [
  "OPEN",
  "IN_ANALYSIS",
  "ASSIGNED",
  "IN_RESOLUTION",
  "RESOLVED",
  "CLOSED",
  "REOPENED",
] as const
export type IncidentStatus = (typeof INCIDENT_STATUSES)[number]

export const INCIDENT_PRIORITIES = ["LOW", "NORMAL", "HIGH", "CRITICAL"] as const
export type IncidentPriority = (typeof INCIDENT_PRIORITIES)[number]

/** Tipos de operación relacionada (una por incidencia como máximo). */
export const INCIDENT_RELATED_TYPES = [
  "RECEIPT_ORDER",
  "RECEIPT",
  "RECEIPT_DISCREPANCY",
  "ORDER",
  "PICKING_ORDER",
  "SHIPMENT",
  "DELIVERY_ATTEMPT",
  "DISPATCH",
] as const
export type IncidentRelatedType = (typeof INCIDENT_RELATED_TYPES)[number]

export const INCIDENT_RESULTS = [
  "CORRECTED",
  "COMPENSATED",
  "NO_ACTION_REQUIRED",
  "CLIENT_NOTIFIED",
  "CLAIM_FILED",
  "OTHER",
] as const
export type IncidentResult = (typeof INCIDENT_RESULTS)[number]

export const COMPENSATION_REFERENCE_TYPES = [
  "INVENTORY_MOVEMENT",
  "RECEIPT",
  "SHIPMENT",
  "DELIVERY_ATTEMPT",
  "ORDER",
] as const
export type CompensationReferenceType = (typeof COMPENSATION_REFERENCE_TYPES)[number]

export const INCIDENT_EVIDENCE_TYPES = ["PHOTO", "DOCUMENT"] as const
export type IncidentEvidenceType = (typeof INCIDENT_EVIDENCE_TYPES)[number]

export const INCIDENT_EVENT_TYPES = [
  "CREATED",
  "STATUS_CHANGED",
  "ASSIGNED",
  "REASSIGNED",
  "PRIORITY_CHANGED",
  "COMMENT_ADDED",
  "EVIDENCE_ADDED",
  "EVIDENCE_VOIDED",
  "RESOLVED",
  "CLOSED",
  "REOPENED",
] as const
export type IncidentEventType = (typeof INCIDENT_EVENT_TYPES)[number]

/**
 * Acciones que el backend habilita para la incidencia y el usuario (`available_actions`).
 * Los desconocidos se ignoran.
 */
export const INCIDENT_ACTIONS = [
  "assign",
  "reassign",
  "analyze",
  "start_resolution",
  "back_to_analysis",
  "resolve",
  "close",
  "reopen",
  "change_priority",
] as const
export type IncidentAction = (typeof INCIDENT_ACTIONS)[number]

// --- Tipos de incidencia ----------------------------------------------------------------------

export interface IncidentType {
  id: string
  code: string
  name: string
  description: string | null
  default_priority: IncidentPriority
  requires_closure_approval: boolean
  is_system: boolean
  is_active: boolean
}

export interface IncidentTypeCreate {
  code: string
  name: string
  description: string | null
  default_priority: IncidentPriority
  requires_closure_approval: boolean
}

export type IncidentTypeUpdate = Partial<Omit<IncidentTypeCreate, "code">>

export interface IncidentTypeListParams {
  is_active?: boolean
}

// --- Incidencias ------------------------------------------------------------------------------

export interface IncidentRelated {
  type: IncidentRelatedType
  id: string
  /** Número legible de la operación (`PED-000001`). */
  number: string | null
  label: string | null
}

export interface IncidentTypeRef {
  id: string
  code: string
  name: string
}

export interface Incident {
  id: string
  number: string
  title: string
  description: string
  type: IncidentTypeRef
  customer_id: string
  customer_name: string
  warehouse_id: string | null
  warehouse_code?: string | null
  priority: IncidentPriority
  status: IncidentStatus
  occurred_at: string | null
  reporter: UserRef | null
  reporter_is_customer: boolean
  /** Para usuarios de cliente solo trae el nombre. */
  assignee: UserRef | null
  related: IncidentRelated | null
  product_id: string | null
  product_sku?: string | null
  product_name?: string | null
  lot_id: string | null
  lot_code?: string | null
  serial_id: string | null
  serial_number?: string | null
  quantity: string | null
  resolved_at: string | null
  closed_at: string | null
  reopened_count: number
  version?: number
  created_at: string
  updated_at: string
}

export interface IncidentEvidence {
  id: string
  evidence_type: IncidentEvidenceType
  file_name: string
  content_type: string
  size_bytes: number
  sha256: string
  description: string | null
  uploaded_by: UserRef | null
  uploaded_at: string
  voided: boolean
  voided_at: string | null
  void_reason: string | null
}

export interface IncidentClosure {
  approved_by: UserRef | null
  closed_at: string
  notes: string | null
}

export interface IncidentResolution {
  id: string
  cause: string
  corrective_action: string
  result: IncidentResult
  notes: string | null
  compensation_reference_type: CompensationReferenceType | null
  compensation_reference_id: string | null
  resolved_by: UserRef | null
  resolved_at: string
  closure: IncidentClosure | null
}

/** `GET /incidents/{id}`. */
export interface IncidentDetail extends Incident {
  evidences: IncidentEvidence[]
  resolutions: IncidentResolution[]
  comments_count: number
  available_actions: string[]
}

export interface IncidentEvent {
  id: string
  event_type: IncidentEventType
  from_status: IncidentStatus | null
  to_status: IncidentStatus | null
  actor: UserRef | null
  is_internal: boolean
  /** Datos del evento (p. ej. `comment`, `reason`, `from_priority`, `to_priority`). */
  data: Record<string, unknown> | null
  created_at: string
}

export interface IncidentComment {
  id: string
  author: UserRef | null
  /** El autor es un usuario de cliente. */
  author_is_customer?: boolean
  body: string
  is_internal: boolean
  created_at: string
}

/** `GET /incidents/summary`: conteos dentro del alcance del usuario. */
export interface IncidentSummary {
  total: number
  by_status: Partial<Record<IncidentStatus, number>>
  by_priority: Partial<Record<IncidentPriority, number>>
}

/** Elemento de `GET /incidents/assignees`. */
export interface IncidentAssignee {
  id: string
  full_name: string
}

export interface IncidentListParams extends PageParams {
  q?: string
  status?: IncidentStatus
  type_id?: string
  priority?: IncidentPriority
  customer_id?: string
  warehouse_id?: string
  assignee_id?: string
  reporter_id?: string
  mine?: boolean
  open_only?: boolean
  related_type?: IncidentRelatedType
  related_id?: string
  product_id?: string
  date_from?: string
  date_to?: string
}

export interface IncidentCreate {
  type_id: string
  customer_id?: string
  warehouse_id?: string | null
  title: string
  description: string
  priority?: IncidentPriority
  occurred_at?: string | null
  related?: { type: IncidentRelatedType; id: string } | null
  product_id?: string | null
  lot_id?: string | null
  serial_id?: string | null
  quantity?: string | null
  assignee_id?: string | null
}

export interface AssignBody {
  assignee_id: string
  comment?: string | null
}

export type TransitionTarget = "IN_ANALYSIS" | "IN_RESOLUTION"

export interface TransitionBody {
  status: IncidentStatus
  comment?: string | null
}

export interface PriorityBody {
  priority: IncidentPriority
  reason: string
}

export interface ResolveBody {
  cause: string
  corrective_action: string
  result: IncidentResult
  notes?: string | null
  compensation_reference?: { type: CompensationReferenceType; id: string } | null
}

export interface CommentBody {
  body: string
  is_internal?: boolean
}

export interface EvidenceUpload {
  file: File
  evidence_type: IncidentEvidenceType
  description?: string | null
}
