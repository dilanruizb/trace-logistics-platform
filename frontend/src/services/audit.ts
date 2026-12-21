import { apiClient, toQueryString } from "@/services/api-client"
import type { Page } from "@/types/api"
import type {
  AuditEntityType,
  AuditEvent,
  AuditListParams,
  IntegrityParams,
  IntegrityResult,
} from "@/types/audit"

interface ReadOptions {
  signal?: AbortSignal
}

function unwrap<T>(value: T[] | { items: T[] }): T[] {
  return Array.isArray(value) ? value : (value?.items ?? [])
}

/** `GET /audit/events` [audit.read, interno]. */
export function listAuditEvents(
  params: AuditListParams = {},
  options: ReadOptions = {}
): Promise<Page<AuditEvent>> {
  const query = toQueryString({
    page: params.page,
    page_size: params.page_size,
    q: params.q?.trim(),
    entity_type: params.entity_type,
    entity_id: params.entity_id?.trim(),
    event_type: params.event_type?.trim(),
    operation: params.operation,
    actor_id: params.actor_id?.trim(),
    customer_id: params.customer_id,
    source: params.source,
    request_id: params.request_id?.trim(),
    status_to: params.status_to,
    date_from: params.date_from,
    date_to: params.date_to,
  })
  return apiClient.get<Page<AuditEvent>>(`/audit/events${query}`, { signal: options.signal })
}

/** `GET /audit/events/{audit_id}` [audit.read, interno]: incluye `changes`. */
export function getAuditEvent(auditId: string, options: ReadOptions = {}): Promise<AuditEvent> {
  return apiClient.get<AuditEvent>(`/audit/events/${encodeURIComponent(auditId)}`, {
    signal: options.signal,
  })
}

/** `GET /audit/entity-types` [audit.read, interno]. */
export async function listAuditEntityTypes(options: ReadOptions = {}): Promise<AuditEntityType[]> {
  const result = await apiClient.get<AuditEntityType[] | { items: AuditEntityType[] }>(
    "/audit/entity-types",
    { signal: options.signal }
  )
  return unwrap(result)
}

/** `GET /audit/integrity` [audit.verify]: sin entidad verifica los últimos registros. */
export function verifyAuditIntegrity(params: IntegrityParams = {}): Promise<IntegrityResult> {
  const query = toQueryString({ entity_type: params.entity_type, entity_id: params.entity_id })
  return apiClient.get<IntegrityResult>(`/audit/integrity${query}`)
}
