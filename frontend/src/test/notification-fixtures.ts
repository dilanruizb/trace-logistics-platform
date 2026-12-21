/**
 * Constructores de registros de la Etapa 11 (notificaciones e integraciones) con la forma exacta
 * del contrato del backend, para responder desde `mockApi` en las pruebas. No son datos de demo:
 * la app nunca los usa.
 */
import {
  NOTIFICATION_CHANNELS,
  NOTIFICATION_EVENT_TYPES,
  type AppNotification,
  type IntegrationDelivery,
  type IntegrationEndpoint,
  type IntegrationStatus,
  type NotificationPreferences,
} from "@/types/notifications"

export function makeNotification(overrides: Partial<AppNotification> = {}): AppNotification {
  return {
    id: "n-1",
    event_type: "incident.opened",
    title: "Incidencia abierta",
    body: "Se abrió la incidencia INC-000001.",
    entity_type: "incident",
    entity_id: "inc-1",
    customer_id: "c-1",
    created_at: "2026-12-21T10:00:00Z",
    read_at: null,
    ...overrides,
  }
}

/** Preferencias como las devuelve el backend: todos los pares evento × canal, con sus defectos. */
export function makePreferences(
  overrides: Partial<NotificationPreferences> = {},
  enabled: (event: string, channel: string) => boolean = (_event, channel) => channel === "in_app"
): NotificationPreferences {
  return {
    items: NOTIFICATION_EVENT_TYPES.flatMap((event_type) =>
      NOTIFICATION_CHANNELS.map((channel) => ({
        event_type,
        channel,
        enabled: enabled(event_type, channel),
        is_default: true,
      }))
    ),
    email_available: false,
    ...overrides,
  }
}

export function makeEndpoint(overrides: Partial<IntegrationEndpoint> = {}): IntegrationEndpoint {
  return {
    id: "ep-1",
    customer_id: "c-1",
    name: "ERP Norte",
    url: "https://erp.norte.example/hooks/trace",
    event_types: ["incident.opened", "shipment.dispatched"],
    secret_env: "WEBHOOK_SECRET_NORTE",
    is_active: true,
    created_at: "2026-12-20T10:00:00Z",
    updated_at: "2026-12-20T10:00:00Z",
    ...overrides,
  }
}

export function makeDelivery(overrides: Partial<IntegrationDelivery> = {}): IntegrationDelivery {
  return {
    id: "d-1",
    endpoint_id: "ep-1",
    endpoint_name: "ERP Norte",
    outbox_id: "o-1",
    event_type: "incident.opened",
    status: "SENT",
    attempts: 1,
    next_attempt_at: null,
    last_status_code: 200,
    last_error: null,
    created_at: "2026-12-21T10:00:00Z",
    ...overrides,
  }
}

export function makeStatus(overrides: Partial<IntegrationStatus> = {}): IntegrationStatus {
  return {
    in_app: { enabled: true },
    email: { configured: false, message: "SMTP no configurado" },
    webhooks: { endpoints_active: 1, endpoints_inactive: 0 },
    outbox: { pending: 0 },
    ...overrides,
  }
}
