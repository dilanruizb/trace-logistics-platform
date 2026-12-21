/**
 * Contratos de notificaciones e integraciones (Etapa 11, `docs/etapa11-integraciones-contrato.md`).
 * El contrato fija tablas y rutas pero no los JSON exactos: estas formas son el supuesto del
 * frontend y se ajustan cuando el backend publique los esquemas.
 */
import type { PageParams } from "@/types/api"

export const NOTIFICATION_CHANNELS = ["in_app", "email"] as const
export type NotificationChannel = (typeof NOTIFICATION_CHANNELS)[number]

export const NOTIFICATION_EVENT_TYPES = [
  "receipt.confirmed",
  "receipt.discrepancy",
  "order.approved",
  "order.rejected",
  "order.picked",
  "shipment.dispatched",
  "shipment.status_changed",
  "delivery.recorded",
  "incident.opened",
  "incident.resolved",
] as const
export type NotificationEventType = (typeof NOTIFICATION_EVENT_TYPES)[number]

export interface AppNotification {
  id: string
  event_type: string
  title: string
  body: string | null
  entity_type: string | null
  entity_id: string | null
  customer_id?: string | null
  created_at: string
  read_at: string | null
}

export interface NotificationListParams extends PageParams {
  unread_only?: boolean
}

/** `GET /notifications/unread-count`. */
export interface UnreadCount {
  unread: number
}

/** `POST /notifications/read-all`. */
export interface ReadAllResult {
  updated?: number
}

export interface NotificationPreference {
  event_type: string
  channel: NotificationChannel
  enabled: boolean
  is_default?: boolean
}

/** `GET|PUT /notification-preferences`. */
export interface NotificationPreferences {
  items: NotificationPreference[]
  email_available?: boolean
}

export interface IntegrationEndpoint {
  id: string
  customer_id: string
  customer?: { id: string; business_name: string } | null
  name: string
  url: string
  event_types: string[]
  /** Nombre de la variable de entorno con el secreto. El secreto nunca viaja ni se guarda. */
  secret_env: string | null
  is_active: boolean
  created_at?: string
  updated_at?: string
}

export interface IntegrationEndpointCreate {
  customer_id?: string
  name: string
  url: string
  event_types: string[]
  secret_env: string | null
  is_active?: boolean
}

export type IntegrationEndpointUpdate = Partial<Omit<IntegrationEndpointCreate, "customer_id">>

export interface IntegrationEndpointListParams extends PageParams {
  customer_id?: string
}

/** `POST /integrations/endpoints/{id}/test`: resultado real del `ping`. */
export interface IntegrationTestResult {
  ok?: boolean
  success?: boolean
  status?: string
  status_code?: number | null
  error?: string | null
  last_error?: string | null
  message?: string | null
  duration_ms?: number | null
}

export const DELIVERY_STATUSES = ["PENDING", "SENT", "FAILED", "SKIPPED"] as const
export type DeliveryStatus = (typeof DELIVERY_STATUSES)[number]

export interface IntegrationDelivery {
  id: string
  endpoint_id: string
  endpoint_name?: string | null
  outbox_id?: string
  event_type?: string | null
  status: DeliveryStatus
  attempts: number
  next_attempt_at: string | null
  last_status_code: number | null
  last_error: string | null
  created_at?: string
}

export interface IntegrationDeliveryListParams extends PageParams {
  status?: DeliveryStatus
  endpoint_id?: string
  customer_id?: string
}

/** `GET /integrations/status`. */
export interface IntegrationStatus {
  email: { configured: boolean; message?: string }
  in_app: { enabled: boolean }
  webhooks: { endpoints_active: number; endpoints_inactive: number }
  outbox: { pending: number }
}
