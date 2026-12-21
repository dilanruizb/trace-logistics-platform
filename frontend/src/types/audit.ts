/**
 * Contratos de auditoría y trazabilidad (Etapa 9, `/api/v1/audit` y `/api/v1/traceability`).
 * Ver `docs/etapa9-auditoria-contrato.md`. Los campos que el contrato no fija con precisión
 * están marcados como supuestos y se confirman con el backend.
 */
import type { Page, PageParams } from "@/types/api"
import type { UserRef } from "@/types/common"

export const AUDIT_OPERATIONS = ["INSERT", "UPDATE"] as const
export type AuditOperation = (typeof AUDIT_OPERATIONS)[number]

export const AUDIT_SOURCES = ["API", "CLI", "WEBHOOK", "MIGRATION", "UNKNOWN"] as const
export type AuditSource = (typeof AUDIT_SOURCES)[number]

export const AUDIT_ACTOR_TYPES = ["USER", "CARRIER_API", "SYSTEM"] as const
export type AuditActorType = (typeof AUDIT_ACTOR_TYPES)[number]

/** Cambio de una columna: `{old, new}` en UPDATE; en INSERT el valor suelto (supuesto). */
export interface AuditColumnChange {
  old?: unknown
  new?: unknown
}

/** `GET /audit/events` (elementos) y `GET /audit/events/{audit_id}`. */
export interface AuditEvent {
  audit_id: string
  occurred_at: string
  entity_type: string
  entity_id: string
  operation: AuditOperation
  event_type: string
  customer_id: string | null
  /** Supuesto: el backend resuelve la razón social además del id. */
  customer_name?: string | null
  actor_user_id: string | null
  /** Supuesto: referencia resuelta del actor (`full_name`). Si falta se muestra el id. */
  actor?: UserRef | null
  actor_type: AuditActorType
  source: AuditSource
  request_id: string | null
  ip_address: string | null
  status_from: string | null
  status_to: string | null
  /** UPDATE: `{col: {old, new}}`; INSERT: `{col: new}`. Puede venir omitido en el listado. */
  changes?: Record<string, unknown> | null
  redacted_columns?: string[] | null
  prev_hash: string | null
  row_hash: string
}

/** Filtros de `GET /audit/events`. */
export interface AuditListParams extends PageParams {
  q?: string
  entity_type?: string
  entity_id?: string
  event_type?: string
  operation?: AuditOperation
  actor_id?: string
  customer_id?: string
  source?: AuditSource
  request_id?: string
  status_to?: string
  date_from?: string
  date_to?: string
}

/** Elemento de `GET /audit/entity-types`. */
export interface AuditEntityType {
  entity_type: string
  label: string
}

/** `GET /audit/integrity`. */
export interface IntegrityResult {
  checked: number
  ok: boolean
  first_broken: { audit_id: string; reason: string } | null
}

export interface IntegrityParams {
  entity_type?: string
  entity_id?: string
}

// --- Trazabilidad ---------------------------------------------------------------------------

export const TIMELINE_KINDS = ["order", "receipt", "shipment"] as const
export type TimelineKind = (typeof TIMELINE_KINDS)[number]

/** Referencia a un registro relacionado de un evento. `type` en mayúsculas (supuesto). */
export interface TraceRef {
  type: string
  id: string
  number: string | null
}

/** Evento de una línea de tiempo o trayectoria. */
export interface TraceEvent {
  id: string
  occurred_at: string
  /** Familia del evento (p. ej. RECEIPT, MOVEMENT, DELIVERY). Valores exactos: a confirmar. */
  kind: string
  title: string
  description: string | null
  ref: TraceRef | null
  quantity: string | null
  warehouse_code: string | null
  /** Solo usuarios internos: el backend lo omite (o lo envía null) para clientes. */
  actor?: UserRef | null
  data?: Record<string, unknown> | null
}

export const TRAJECTORY_SUBJECTS = ["product", "lot", "serial"] as const
export type TrajectorySubject = (typeof TRAJECTORY_SUBJECTS)[number]

export interface StockByLocation {
  warehouse_code: string
  location_code: string
  quantity: string
}

/** Resumen actual de la trayectoria (supuesto de forma). */
export interface TrajectorySummary {
  /** Texto principal: nombre del producto, código del lote o número de serie. */
  label?: string | null
  sku?: string | null
  product_id?: string | null
  status: string | null
  owner: { id: string; name: string } | null
  /** Solo internos. */
  stock_by_location?: StockByLocation[] | null
}

/** `GET /traceability/products|lots|series/{id}`: página de eventos + resumen (supuesto). */
export interface Trajectory extends Page<TraceEvent> {
  summary: TrajectorySummary | null
}

export interface TrajectoryParams extends PageParams {
  kind?: string
  date_from?: string
  date_to?: string
  lot_id?: string
  serial_id?: string
}

/** Elemento de `GET /traceability/search` (supuesto: `type` indica el tipo de acceso directo). */
export interface TraceSearchResult {
  type: string
  id: string
  label: string
  description: string | null
}
