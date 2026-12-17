/**
 * Contratos de entregas y evidencias (Etapa 7). Cantidades como string decimal.
 * Ver `docs/etapa7-entregas-contrato.md`. La ubicación siempre es DECLARADA: nunca verificada.
 */
import type { UserRef } from "@/types/common"
import type { Destination } from "@/types/requests"
import type { ShipmentStatus } from "@/types/shipments"

export const DELIVERY_RESULTS = ["DELIVERED", "PARTIAL", "FAILED"] as const
export type DeliveryResult = (typeof DELIVERY_RESULTS)[number]

export const FAILURE_REASONS = [
  "ABSENT",
  "WRONG_ADDRESS",
  "REFUSED",
  "ADDRESS_INACCESSIBLE",
  "CLOSED",
  "OTHER",
] as const
export type FailureReason = (typeof FAILURE_REASONS)[number]

export const EVIDENCE_TYPES = ["SIGNATURE", "PHOTO", "DOCUMENT"] as const
export type EvidenceType = (typeof EVIDENCE_TYPES)[number]

export interface DeclaredLocation {
  latitude: string | number | null
  longitude: string | number | null
  text: string | null
  /** Siempre `DECLARED`. */
  source: "DECLARED"
}

export interface DeliveryEvidence {
  id: string
  evidence_type: EvidenceType
  file_name: string
  content_type: string
  size_bytes: number
  sha256: string
  description: string | null
  captured_at: string | null
  declared_location: DeclaredLocation | null
  uploaded_by: UserRef | null
  uploaded_at: string
  voided: boolean
  voided_at: string | null
  void_reason: string | null
}

export interface DeliveryAttemptItem {
  shipment_item_id: string
  product_sku: string
  product_name: string
  delivered_quantity: string
}

export interface DeliveryAttempt {
  id: string
  number: string
  attempt_number: number
  shipment: { id: string; number: string }
  result: DeliveryResult
  attempted_at: string
  receiver_name: string | null
  receiver_document: string | null
  receiver_relationship: string | null
  failure_reason: FailureReason | null
  /** Los clientes no lo reciben. */
  notes?: string | null
  delivery_address: Destination | null
  declared_location: DeclaredLocation | null
  /** Los clientes no lo reciben. */
  recorded_by?: UserRef | null
  recorded_by_carrier_user: boolean
  items: DeliveryAttemptItem[]
  evidences: DeliveryEvidence[]
  created_at: string
}

export interface DeliveryItem {
  id: string
  package_number: string
  product_sku: string
  product_name: string
  lot_code: string | null
  serial_number: string | null
  quantity: string
  delivered_quantity: string
  returned_quantity: string
  pending_quantity: string
}

/** `GET /shipments/{id}/delivery` (y respuesta de `POST /shipments/{id}/reschedule`). */
export interface Delivery {
  shipment: { id: string; number: string; tracking_code: string; status: ShipmentStatus }
  items: DeliveryItem[]
  attempts_used: number
  max_attempts: number
  can_record: boolean
  can_reschedule: boolean
  scheduled_for: string | null
  attempts: DeliveryAttempt[]
}

export interface AttemptEvidenceMeta {
  /** Nombre del campo de archivo en el multipart (`file0`, `file1`, …). */
  field: string
  evidence_type: EvidenceType
  description?: string | null
  captured_at?: string | null
  declared_latitude?: number | null
  declared_longitude?: number | null
}

/** Campo `data` (JSON) de `POST /shipments/{id}/delivery-attempts`. */
export interface AttemptData {
  result: DeliveryResult
  attempted_at?: string | null
  receiver_name?: string | null
  receiver_document?: string | null
  receiver_relationship?: string | null
  failure_reason?: FailureReason | null
  notes?: string | null
  declared_latitude?: number | null
  declared_longitude?: number | null
  declared_location_text?: string | null
  items?: { shipment_item_id: string; delivered_quantity: string }[]
  evidences: AttemptEvidenceMeta[]
}

export interface AttemptEvidenceFile {
  file: File
  meta: Omit<AttemptEvidenceMeta, "field">
}

export interface RescheduleBody {
  scheduled_for: string
  reason?: string | null
}
