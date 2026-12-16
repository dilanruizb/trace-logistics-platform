import { apiClient, toQueryString } from "@/services/api-client"
import type { Page } from "@/types/api"
import type { UserDetail, UserListParams, UserSummary } from "@/types/users"

interface ReadOptions {
  signal?: AbortSignal
}

/** `GET /users` [users.read]: listado paginado, filtrado por alcance en el backend. */
export function listUsers(
  params: UserListParams = {},
  options: ReadOptions = {}
): Promise<Page<UserSummary>> {
  const query = toQueryString({
    page: params.page,
    page_size: params.page_size,
    q: params.q?.trim(),
    is_active: params.is_active,
    customer_id: params.customer_id,
  })
  return apiClient.get<Page<UserSummary>>(`/users${query}`, { signal: options.signal })
}

/** `GET /users/{id}` [users.read]. */
export function getUser(id: string, options: ReadOptions = {}): Promise<UserDetail> {
  return apiClient.get<UserDetail>(`/users/${encodeURIComponent(id)}`, { signal: options.signal })
}
