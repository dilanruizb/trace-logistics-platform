import { apiClient, toQueryString } from "@/services/api-client"
import type { Page } from "@/types/api"
import type {
  AppNotification,
  IntegrationDelivery,
  IntegrationDeliveryListParams,
  IntegrationEndpoint,
  IntegrationEndpointCreate,
  IntegrationEndpointListParams,
  IntegrationEndpointUpdate,
  IntegrationStatus,
  IntegrationTestResult,
  NotificationListParams,
  NotificationPreferences,
  ReadAllResult,
  UnreadCount,
} from "@/types/notifications"

interface ReadOptions {
  signal?: AbortSignal
}

const idPath = (id: string) => encodeURIComponent(id)

/** `GET /notifications` [notifications.read]: solo las propias. */
export function listNotifications(
  params: NotificationListParams = {},
  options: ReadOptions = {}
): Promise<Page<AppNotification>> {
  const query = toQueryString({
    page: params.page,
    page_size: params.page_size,
    unread_only: params.unread_only,
  })
  return apiClient.get<Page<AppNotification>>(`/notifications${query}`, { signal: options.signal })
}

/** `GET /notifications/unread-count`. */
export function getUnreadCount(options: ReadOptions = {}): Promise<UnreadCount> {
  return apiClient.get<UnreadCount>("/notifications/unread-count", { signal: options.signal })
}

/** `POST /notifications/{id}/read`. */
export function markNotificationRead(id: string): Promise<AppNotification> {
  return apiClient.post<AppNotification>(`/notifications/${idPath(id)}/read`)
}

/** `POST /notifications/read-all`. */
export function markAllNotificationsRead(): Promise<ReadAllResult> {
  return apiClient.post<ReadAllResult>("/notifications/read-all")
}

/** `GET /notification-preferences`. */
export function getNotificationPreferences(
  options: ReadOptions = {}
): Promise<NotificationPreferences> {
  return apiClient.get<NotificationPreferences>("/notification-preferences", {
    signal: options.signal,
  })
}

/** `PUT /notification-preferences`. */
export function saveNotificationPreferences(
  body: NotificationPreferences
): Promise<NotificationPreferences> {
  return apiClient.put<NotificationPreferences>("/notification-preferences", body)
}

/** `GET /integrations/endpoints` [integrations.manage]. */
export function listIntegrationEndpoints(
  params: IntegrationEndpointListParams = {},
  options: ReadOptions = {}
): Promise<Page<IntegrationEndpoint>> {
  const query = toQueryString({
    page: params.page,
    page_size: params.page_size,
    customer_id: params.customer_id,
  })
  return apiClient.get<Page<IntegrationEndpoint>>(`/integrations/endpoints${query}`, {
    signal: options.signal,
  })
}

/** `POST /integrations/endpoints`. */
export function createIntegrationEndpoint(
  body: IntegrationEndpointCreate
): Promise<IntegrationEndpoint> {
  return apiClient.post<IntegrationEndpoint>("/integrations/endpoints", body)
}

/** `PATCH /integrations/endpoints/{id}`. */
export function updateIntegrationEndpoint(
  id: string,
  body: IntegrationEndpointUpdate
): Promise<IntegrationEndpoint> {
  return apiClient.patch<IntegrationEndpoint>(`/integrations/endpoints/${idPath(id)}`, body)
}

/** `POST /integrations/endpoints/{id}/test`: envía un `ping` real. */
export function testIntegrationEndpoint(id: string): Promise<IntegrationTestResult> {
  return apiClient.post<IntegrationTestResult>(`/integrations/endpoints/${idPath(id)}/test`)
}

/** `GET /integrations/deliveries`. */
export function listIntegrationDeliveries(
  params: IntegrationDeliveryListParams = {},
  options: ReadOptions = {}
): Promise<Page<IntegrationDelivery>> {
  const query = toQueryString({
    page: params.page,
    page_size: params.page_size,
    status: params.status,
    endpoint_id: params.endpoint_id,
    customer_id: params.customer_id,
  })
  return apiClient.get<Page<IntegrationDelivery>>(`/integrations/deliveries${query}`, {
    signal: options.signal,
  })
}

/** `POST /integrations/deliveries/{id}/retry`. */
export function retryIntegrationDelivery(id: string): Promise<IntegrationDelivery> {
  return apiClient.post<IntegrationDelivery>(`/integrations/deliveries/${idPath(id)}/retry`)
}

/** `GET /integrations/status`. */
export function getIntegrationStatus(options: ReadOptions = {}): Promise<IntegrationStatus> {
  return apiClient.get<IntegrationStatus>("/integrations/status", { signal: options.signal })
}
