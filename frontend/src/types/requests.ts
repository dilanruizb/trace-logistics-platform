/**
 * Contratos de solicitudes, aprobaciones y políticas (Etapa 5: `/requests`, `/approvals`,
 * `/approval-policies`). Cantidades como string decimal (`"12.000"`).
 */
import type { PageParams } from "@/types/api"
import type { AuditFields, UserRef } from "@/types/common"
import type { TrackingType, UnitOfMeasure } from "@/types/products"

export const REQUEST_TYPES = ["DISPATCH", "PICKUP", "INBOUND"] as const
export type RequestType = (typeof REQUEST_TYPES)[number]

export const PRIORITIES = ["LOW", "NORMAL", "HIGH", "URGENT"] as const
export type Priority = (typeof PRIORITIES)[number]

export const REQUEST_STATUSES = [
  "DRAFT",
  "SUBMITTED",
  "APPROVED",
  "CONVERTED",
  "REJECTED",
  "CANCELLED",
] as const
export type RequestStatus = (typeof REQUEST_STATUSES)[number]

export const APPROVAL_DECISIONS = ["APPROVED", "REJECTED", "AUTO_APPROVED"] as const
export type ApprovalDecision = (typeof APPROVAL_DECISIONS)[number]

/**
 * Destino de una solicitud: obligatorio en `DISPATCH` (con `recipient_name` y `address`),
 * opcional en `PICKUP` (datos de quien retira) y prohibido en `INBOUND`.
 */
export interface Destination {
  recipient_name: string
  address: string | null
  city: string | null
  province: string | null
  postal_code: string | null
  /** ISO 3166-1 alfa-2; por defecto `"AR"`. */
  country_code: string | null
  phone: string | null
  email: string | null
}

export interface RequestLine {
  id: string
  product_id: string
  product_sku: string
  product_name: string
  unit_of_measure: UnitOfMeasure
  tracking_type: TrackingType
  lot_id: string | null
  lot_code: string | null
  quantity: string
  notes: string | null
}

/** Adjunto de una solicitud (misma validación que las evidencias de recepción). */
export interface Attachment {
  id: string
  file_name: string
  content_type: string
  size_bytes: number
  sha256: string
  description: string | null
  uploaded_at: string
  uploaded_by: UserRef | null
}

/** Decisión registrada sobre una versión de la solicitud. */
export interface Approval {
  id: string
  request_id: string
  request_version: number
  /** `null` = sistema (aprobación automática). */
  approver: UserRef | null
  decision: ApprovalDecision
  notes: string | null
  rejection_reason: string | null
  decided_at: string
  /** Es de la versión vigente (las de versiones retiradas quedan en el historial). */
  counts: boolean
}

/** `GET /requests/{id}` y elementos de `GET /requests` y `GET /approvals/pending`. */
export interface OperationRequest extends AuditFields {
  id: string
  number: string
  customer_id: string
  customer_name: string
  request_type: RequestType
  warehouse_id: string
  warehouse_code: string
  priority: Priority
  required_date: string | null
  status: RequestStatus
  version: number
  requested_by: UserRef
  submitted_at: string | null
  destination: Destination | null
  supplier_name: string | null
  notes: string | null
  lines: RequestLine[]
  attachments: Attachment[]
  approvals: Approval[]
  /** Congelado al enviar la solicitud. */
  required_approvals: number
  /** Congelado al enviar la solicitud. */
  self_approval_allowed: boolean
  order_id: string | null
  order_number: string | null
  receipt_order_id: string | null
  receipt_order_number: string | null
  cancelled_reason: string | null
  rejection_reason: string | null
}

/** Elemento de `GET /requests/warehouse-options` (depósitos activos para solicitudes). */
export interface RequestWarehouseOption {
  id: string
  code: string
  name: string
  city: string | null
}

/** Filtros de `GET /requests`. */
export interface RequestListParams extends PageParams {
  q?: string
  customer_id?: string
  warehouse_id?: string
  request_type?: RequestType
  status?: RequestStatus
  priority?: Priority
  requested_by_me?: boolean
  date_from?: string
  date_to?: string
}

/** Filtros de `GET /approvals/pending`. */
export interface PendingApprovalParams extends PageParams {
  customer_id?: string
  warehouse_id?: string
  request_type?: RequestType
  priority?: Priority
}

export interface RequestLineInput {
  product_id: string
  lot_id?: string | null
  quantity: string
  notes?: string | null
}

export type DestinationInput = Omit<Destination, "address"> & { address?: string | null }

/** Cuerpo de `POST /requests` (crea en `DRAFT`). */
export interface RequestCreate {
  /** Obligatorio para internos; los externos quedan forzados a su cliente. */
  customer_id?: string
  request_type: RequestType
  warehouse_id: string
  priority: Priority
  required_date?: string | null
  destination?: DestinationInput | null
  supplier_name?: string | null
  notes?: string | null
  lines: RequestLineInput[]
}

/** Cuerpo de `PATCH /requests/{id}` (solo `DRAFT`: cabecera y líneas completas). */
export type RequestUpdate = Partial<Omit<RequestCreate, "customer_id">>

/** Cuerpo de `POST /requests/{id}/withdraw` y `/cancel`. */
export interface RequestReason {
  reason: string
}

/** Cuerpo de `POST /requests/{id}/approve`. */
export interface ApproveBody {
  notes?: string | null
  /** Omitida una línea = se aprueba lo pedido. */
  lines?: { line_id: string; approved_quantity: string }[]
}

/** Cuerpo de `POST /requests/{id}/reject`. */
export interface RejectBody {
  /** 5..500 caracteres. */
  rejection_reason: string
  notes?: string | null
}

/** Política de aprobación (`/approval-policies`). */
export interface ApprovalPolicy extends AuditFields {
  id: string
  /** `null` = por defecto para todos los clientes. */
  customer_id: string | null
  customer_name: string | null
  /** `null` = todos los tipos. */
  request_type: RequestType | null
  requires_approval: boolean
  /** 1..3. */
  required_approvals: number
  allow_self_approval: boolean
  is_active: boolean
}

export interface ApprovalPolicyListParams extends PageParams {
  customer_id?: string
  request_type?: RequestType
  is_active?: boolean
}

/** Cuerpo de `POST /approval-policies`. */
export interface ApprovalPolicyCreate {
  customer_id: string | null
  request_type: RequestType | null
  requires_approval: boolean
  required_approvals: number
  allow_self_approval: boolean
}

/** Cuerpo de `PATCH /approval-policies/{id}`: cliente y tipo no cambian después del alta. */
export type ApprovalPolicyUpdate = Partial<
  Pick<ApprovalPolicyCreate, "requires_approval" | "required_approvals" | "allow_self_approval">
>
