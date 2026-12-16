import { apiClient, toQueryString } from "@/services/api-client"
import type { Page } from "@/types/api"
import type {
  Product,
  ProductCreate,
  ProductListParams,
  ProductTransferOwner,
  ProductUpdate,
} from "@/types/products"

interface ReadOptions {
  signal?: AbortSignal
}

const base = (id: string) => `/products/${encodeURIComponent(id)}`

/** `GET /products` [products.read]. */
export function listProducts(
  params: ProductListParams = {},
  options: ReadOptions = {}
): Promise<Page<Product>> {
  const query = toQueryString({
    page: params.page,
    page_size: params.page_size,
    q: params.q?.trim(),
    customer_id: params.customer_id,
    category_id: params.category_id,
    include_subcategories: params.include_subcategories,
    tracking_type: params.tracking_type,
    is_active: params.is_active,
  })
  return apiClient.get<Page<Product>>(`/products${query}`, { signal: options.signal })
}

/** `GET /products/{id}` [products.read]. */
export function getProduct(id: string, options: ReadOptions = {}): Promise<Product> {
  return apiClient.get<Product>(base(id), { signal: options.signal })
}

/** `POST /products` [products.create]. */
export function createProduct(body: ProductCreate): Promise<Product> {
  return apiClient.post<Product>("/products", body)
}

/** `PATCH /products/{id}` [products.update] (todo menos `customer_id` y `sku`). */
export function updateProduct(id: string, body: ProductUpdate): Promise<Product> {
  return apiClient.patch<Product>(base(id), body)
}

/** `POST /products/{id}/disable` | `/enable` [products.disable]. */
export function setProductActive(id: string, active: boolean): Promise<Product> {
  return apiClient.post<Product>(`${base(id)}/${active ? "enable" : "disable"}`)
}

/** `POST /products/{id}/transfer-owner` [products.transfer_owner, alcance global]. */
export function transferProductOwner(id: string, body: ProductTransferOwner): Promise<Product> {
  return apiClient.post<Product>(`${base(id)}/transfer-owner`, body)
}
