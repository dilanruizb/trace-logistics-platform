import { apiClient, toQueryString } from "@/services/api-client"
import type { Page } from "@/types/api"
import type {
  ApprovalPolicy,
  ApprovalPolicyCreate,
  ApprovalPolicyListParams,
  ApprovalPolicyUpdate,
} from "@/types/requests"

interface ReadOptions {
  signal?: AbortSignal
}

const base = (id: string) => `/approval-policies/${encodeURIComponent(id)}`

/** `GET /approval-policies` [approvals.manage o approvals.decide]: paginado. */
export function listApprovalPolicies(
  params: ApprovalPolicyListParams = {},
  options: ReadOptions = {}
): Promise<Page<ApprovalPolicy>> {
  const query = toQueryString({
    page: params.page,
    page_size: params.page_size,
    customer_id: params.customer_id,
    request_type: params.request_type,
    is_active: params.is_active,
  })
  return apiClient.get<Page<ApprovalPolicy>>(`/approval-policies${query}`, {
    signal: options.signal,
  })
}

/** `POST /approval-policies` [approvals.manage]. */
export function createApprovalPolicy(body: ApprovalPolicyCreate): Promise<ApprovalPolicy> {
  return apiClient.post<ApprovalPolicy>("/approval-policies", body)
}

/** `PATCH /approval-policies/{id}` [approvals.manage]: solo las reglas (no cliente ni tipo). */
export function updateApprovalPolicy(
  id: string,
  body: ApprovalPolicyUpdate
): Promise<ApprovalPolicy> {
  return apiClient.patch<ApprovalPolicy>(base(id), body)
}

/** `POST /approval-policies/{id}/disable` | `/enable` [approvals.manage]. */
export function setApprovalPolicyActive(id: string, active: boolean): Promise<ApprovalPolicy> {
  return apiClient.post<ApprovalPolicy>(`${base(id)}/${active ? "enable" : "disable"}`)
}
