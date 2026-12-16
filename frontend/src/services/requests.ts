import { apiClient, apiDownload, toQueryString, type DownloadedFile } from "@/services/api-client"
import type { Page } from "@/types/api"
import type {
  ApproveBody,
  Attachment,
  OperationRequest,
  PendingApprovalParams,
  RejectBody,
  RequestCreate,
  RequestListParams,
  RequestReason,
  RequestUpdate,
  RequestWarehouseOption,
} from "@/types/requests"

interface ReadOptions {
  signal?: AbortSignal
}

const base = (id: string) => `/requests/${encodeURIComponent(id)}`

/** `GET /requests` [requests.read] (más nuevas primero). */
export function listRequests(
  params: RequestListParams = {},
  options: ReadOptions = {}
): Promise<Page<OperationRequest>> {
  const query = toQueryString({
    page: params.page,
    page_size: params.page_size,
    q: params.q?.trim(),
    customer_id: params.customer_id,
    warehouse_id: params.warehouse_id,
    request_type: params.request_type,
    status: params.status,
    priority: params.priority,
    requested_by_me: params.requested_by_me ? true : undefined,
    date_from: params.date_from,
    date_to: params.date_to,
  })
  return apiClient.get<Page<OperationRequest>>(`/requests${query}`, { signal: options.signal })
}

/**
 * `GET /requests/warehouse-options` [orders.create o requests.read]: depósitos activos para
 * solicitudes (también para usuarios de cliente).
 */
export function listRequestWarehouseOptions(
  options: ReadOptions = {}
): Promise<RequestWarehouseOption[]> {
  return apiClient.get<RequestWarehouseOption[]>("/requests/warehouse-options", {
    signal: options.signal,
  })
}

/** `GET /requests/{id}` [requests.read]. */
export function getRequest(id: string, options: ReadOptions = {}): Promise<OperationRequest> {
  return apiClient.get<OperationRequest>(base(id), { signal: options.signal })
}

/** `POST /requests` [orders.create]: crea en `DRAFT`. */
export function createRequest(body: RequestCreate): Promise<OperationRequest> {
  return apiClient.post<OperationRequest>("/requests", body)
}

/** `PATCH /requests/{id}` [orders.create]: solo `DRAFT` (si no, 409 `request_not_editable`). */
export function updateRequest(id: string, body: RequestUpdate): Promise<OperationRequest> {
  return apiClient.patch<OperationRequest>(base(id), body)
}

/** `POST /requests/{id}/submit` [orders.create]. */
export function submitRequest(id: string): Promise<OperationRequest> {
  return apiClient.post<OperationRequest>(`${base(id)}/submit`)
}

/** `POST /requests/{id}/withdraw` [orders.create]: `SUBMITTED` → `DRAFT`. */
export function withdrawRequest(id: string, body: RequestReason): Promise<OperationRequest> {
  return apiClient.post<OperationRequest>(`${base(id)}/withdraw`, body)
}

/** `POST /requests/{id}/cancel` [orders.create]: desde `DRAFT` o `SUBMITTED`. */
export function cancelRequest(id: string, body: RequestReason): Promise<OperationRequest> {
  return apiClient.post<OperationRequest>(`${base(id)}/cancel`, body)
}

/** `POST /requests/{id}/attachments` (multipart: `file` y `description`) [orders.create]. */
export function uploadAttachment(
  requestId: string,
  file: File,
  description?: string | null
): Promise<Attachment> {
  const form = new FormData()
  form.append("file", file, file.name)
  if (description) form.append("description", description)
  return apiClient.post<Attachment>(`${base(requestId)}/attachments`, form)
}

/** `GET /requests/{id}/attachments/{attachment_id}/download` con el token de la sesión. */
export function downloadAttachment(
  requestId: string,
  attachmentId: string
): Promise<DownloadedFile> {
  return apiDownload(`${base(requestId)}/attachments/${encodeURIComponent(attachmentId)}/download`)
}

/** `GET /approvals/pending` [approvals.decide]: solicitudes que el usuario puede decidir. */
export function listPendingApprovals(
  params: PendingApprovalParams = {},
  options: ReadOptions = {}
): Promise<Page<OperationRequest>> {
  const query = toQueryString({
    page: params.page,
    page_size: params.page_size,
    customer_id: params.customer_id,
    warehouse_id: params.warehouse_id,
    request_type: params.request_type,
    priority: params.priority,
  })
  return apiClient.get<Page<OperationRequest>>(`/approvals/pending${query}`, {
    signal: options.signal,
  })
}

/** `POST /requests/{id}/approve` [approvals.decide]. */
export function approveRequest(id: string, body: ApproveBody): Promise<OperationRequest> {
  return apiClient.post<OperationRequest>(`${base(id)}/approve`, body)
}

/** `POST /requests/{id}/reject` [approvals.decide]. */
export function rejectRequest(id: string, body: RejectBody): Promise<OperationRequest> {
  return apiClient.post<OperationRequest>(`${base(id)}/reject`, body)
}
