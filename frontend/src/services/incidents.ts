import { apiClient, apiDownload, toQueryString, type DownloadedFile } from "@/services/api-client"
import type { Page } from "@/types/api"
import type {
  AssignBody,
  CommentBody,
  EvidenceUpload,
  Incident,
  IncidentAssignee,
  IncidentComment,
  IncidentCreate,
  IncidentDetail,
  IncidentEvent,
  IncidentEvidence,
  IncidentListParams,
  IncidentSummary,
  IncidentType,
  IncidentTypeCreate,
  IncidentTypeListParams,
  IncidentTypeUpdate,
  PriorityBody,
  ResolveBody,
  TransitionBody,
} from "@/types/incidents"

interface ReadOptions {
  signal?: AbortSignal
}

const incidentBase = (id: string) => `/incidents/${encodeURIComponent(id)}`
const typeBase = (id: string) => `/incident-types/${encodeURIComponent(id)}`

/** Acepta una lista simple o una página (`{items}`): el contrato no fija la forma exacta. */
export function unwrapList<T>(value: T[] | { items: T[] }): T[] {
  return Array.isArray(value) ? value : (value?.items ?? [])
}

// --- Tipos ------------------------------------------------------------------------------------

/** `GET /incident-types` [incidents.read]. */
export async function listIncidentTypes(
  params: IncidentTypeListParams = {},
  options: ReadOptions = {}
): Promise<IncidentType[]> {
  const query = toQueryString({ is_active: params.is_active })
  const result = await apiClient.get<IncidentType[] | { items: IncidentType[] }>(
    `/incident-types${query}`,
    { signal: options.signal }
  )
  return unwrapList(result)
}

/** `POST /incident-types` [incidents.configure, interno]. */
export function createIncidentType(body: IncidentTypeCreate): Promise<IncidentType> {
  return apiClient.post<IncidentType>("/incident-types", body)
}

/** `PATCH /incident-types/{id}` [incidents.configure, interno]. */
export function updateIncidentType(id: string, body: IncidentTypeUpdate): Promise<IncidentType> {
  return apiClient.patch<IncidentType>(typeBase(id), body)
}

/** `POST /incident-types/{id}/disable|enable` [incidents.configure, interno]. */
export function setIncidentTypeActive(id: string, active: boolean): Promise<IncidentType> {
  return apiClient.post<IncidentType>(`${typeBase(id)}/${active ? "enable" : "disable"}`)
}

// --- Incidencias ------------------------------------------------------------------------------

/** `GET /incidents` [incidents.read]. */
export function listIncidents(
  params: IncidentListParams = {},
  options: ReadOptions = {}
): Promise<Page<Incident>> {
  const query = toQueryString({
    page: params.page,
    page_size: params.page_size,
    q: params.q?.trim(),
    status: params.status,
    type_id: params.type_id,
    priority: params.priority,
    customer_id: params.customer_id,
    warehouse_id: params.warehouse_id,
    assignee_id: params.assignee_id,
    reporter_id: params.reporter_id,
    mine: params.mine,
    open_only: params.open_only,
    related_type: params.related_type,
    related_id: params.related_id,
    product_id: params.product_id,
    date_from: params.date_from,
    date_to: params.date_to,
  })
  return apiClient.get<Page<Incident>>(`/incidents${query}`, { signal: options.signal })
}

/** `GET /incidents/summary` [incidents.read]: conteos por estado y prioridad. */
export function getIncidentSummary(options: ReadOptions = {}): Promise<IncidentSummary> {
  return apiClient.get<IncidentSummary>("/incidents/summary", { signal: options.signal })
}

/** `GET /incidents/assignees` [incidents.manage, interno]: responsables elegibles del cliente. */
export async function listIncidentAssignees(
  customerId: string | null | undefined,
  options: ReadOptions = {}
): Promise<IncidentAssignee[]> {
  const query = toQueryString({ customer_id: customerId || undefined })
  const result = await apiClient.get<{ items: IncidentAssignee[] }>(
    `/incidents/assignees${query}`,
    { signal: options.signal }
  )
  return unwrapList(result)
}

/** `GET /incidents/{id}` [incidents.read]. */
export function getIncident(id: string, options: ReadOptions = {}): Promise<IncidentDetail> {
  return apiClient.get<IncidentDetail>(incidentBase(id), { signal: options.signal })
}

/** `POST /incidents` [incidents.create]. */
export function createIncident(body: IncidentCreate): Promise<IncidentDetail> {
  return apiClient.post<IncidentDetail>("/incidents", body)
}

/** `GET /incidents/{id}/timeline`: eventos cronológicos (sin los internos para clientes). */
export async function getIncidentTimeline(
  id: string,
  options: ReadOptions = {}
): Promise<IncidentEvent[]> {
  const result = await apiClient.get<IncidentEvent[] | { items: IncidentEvent[] }>(
    `${incidentBase(id)}/timeline`,
    { signal: options.signal }
  )
  return unwrapList(result)
}

/** `POST /incidents/{id}/assign` [incidents.manage, interno]. */
export function assignIncident(id: string, body: AssignBody): Promise<IncidentDetail> {
  return apiClient.post<IncidentDetail>(`${incidentBase(id)}/assign`, body)
}

/** `POST /incidents/{id}/transition` [incidents.manage, interno]. */
export function transitionIncident(id: string, body: TransitionBody): Promise<IncidentDetail> {
  return apiClient.post<IncidentDetail>(`${incidentBase(id)}/transition`, body)
}

/** `POST /incidents/{id}/priority` [incidents.manage, interno]. */
export function changeIncidentPriority(id: string, body: PriorityBody): Promise<IncidentDetail> {
  return apiClient.post<IncidentDetail>(`${incidentBase(id)}/priority`, body)
}

/** `POST /incidents/{id}/resolve` [incidents.manage, interno]. */
export function resolveIncident(id: string, body: ResolveBody): Promise<IncidentDetail> {
  return apiClient.post<IncidentDetail>(`${incidentBase(id)}/resolve`, body)
}

/** `POST /incidents/{id}/close` [incidents.manage / approve_closure, interno]. */
export function closeIncident(id: string, notes: string | null): Promise<IncidentDetail> {
  return apiClient.post<IncidentDetail>(`${incidentBase(id)}/close`, notes ? { notes } : {})
}

/** `POST /incidents/{id}/reopen` [incidents.reopen, interno]. */
export function reopenIncident(id: string, reason: string): Promise<IncidentDetail> {
  return apiClient.post<IncidentDetail>(`${incidentBase(id)}/reopen`, { reason })
}

/** `GET /incidents/{id}/comments` [incidents.read]. */
export async function listIncidentComments(
  id: string,
  options: ReadOptions = {}
): Promise<IncidentComment[]> {
  const result = await apiClient.get<IncidentComment[] | { items: IncidentComment[] }>(
    `${incidentBase(id)}/comments`,
    { signal: options.signal }
  )
  return unwrapList(result)
}

/** `POST /incidents/{id}/comments` [incidents.create]. */
export function addIncidentComment(id: string, body: CommentBody): Promise<IncidentComment> {
  return apiClient.post<IncidentComment>(`${incidentBase(id)}/comments`, body)
}

/** `POST /incidents/{id}/evidences`, multipart (`file`, `evidence_type`, `description`). */
export function uploadIncidentEvidence(
  id: string,
  upload: EvidenceUpload
): Promise<IncidentEvidence> {
  const form = new FormData()
  form.append("file", upload.file, upload.file.name)
  form.append("evidence_type", upload.evidence_type)
  if (upload.description) form.append("description", upload.description)
  return apiClient.post<IncidentEvidence>(`${incidentBase(id)}/evidences`, form)
}

/** `GET /incidents/{id}/evidences/{evidence_id}/download`: archivo con el token de la sesión. */
export function downloadIncidentEvidence(
  incidentId: string,
  evidenceId: string
): Promise<DownloadedFile> {
  return apiDownload(
    `${incidentBase(incidentId)}/evidences/${encodeURIComponent(evidenceId)}/download`
  )
}

/** `POST /incidents/{id}/evidences/{evidence_id}/void` [incidents.manage, interno]. */
export function voidIncidentEvidence(
  incidentId: string,
  evidenceId: string,
  reason: string
): Promise<unknown> {
  return apiClient.post(
    `${incidentBase(incidentId)}/evidences/${encodeURIComponent(evidenceId)}/void`,
    { reason }
  )
}
