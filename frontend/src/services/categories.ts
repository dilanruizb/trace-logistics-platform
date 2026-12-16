import { apiClient, toQueryString } from "@/services/api-client"
import type { Page } from "@/types/api"
import type {
  Category,
  CategoryCreate,
  CategoryListParams,
  CategoryNode,
  CategoryTreeParams,
  CategoryUpdate,
} from "@/types/categories"

interface ReadOptions {
  signal?: AbortSignal
}

const base = (id: string) => `/categories/${encodeURIComponent(id)}`

/** `GET /categories` [products.read]: ordenado por `path`. */
export function listCategories(
  params: CategoryListParams = {},
  options: ReadOptions = {}
): Promise<Page<Category>> {
  const query = toQueryString({
    page: params.page,
    page_size: params.page_size,
    q: params.q?.trim(),
    customer_id: params.customer_id,
    scope: params.scope,
    parent_id: params.parent_id,
    root_only: params.root_only,
    is_active: params.is_active,
  })
  return apiClient.get<Page<Category>>(`/categories${query}`, { signal: options.signal })
}

/** `GET /categories/tree` [products.read]: árbol completo. */
export function getCategoryTree(
  params: CategoryTreeParams = {},
  options: ReadOptions = {}
): Promise<CategoryNode[]> {
  const query = toQueryString({ customer_id: params.customer_id, is_active: params.is_active })
  return apiClient.get<CategoryNode[]>(`/categories/tree${query}`, { signal: options.signal })
}

/** `GET /categories/{id}` [products.read]. */
export function getCategory(id: string, options: ReadOptions = {}): Promise<Category> {
  return apiClient.get<Category>(base(id), { signal: options.signal })
}

/** `POST /categories` [categories.manage]. */
export function createCategory(body: CategoryCreate): Promise<Category> {
  return apiClient.post<Category>("/categories", body)
}

/** `PATCH /categories/{id}` [categories.manage]. */
export function updateCategory(id: string, body: CategoryUpdate): Promise<Category> {
  return apiClient.patch<Category>(base(id), body)
}

/** `POST /categories/{id}/disable` | `/enable` [categories.manage]. */
export function setCategoryActive(id: string, active: boolean): Promise<Category> {
  return apiClient.post<Category>(`${base(id)}/${active ? "enable" : "disable"}`)
}
