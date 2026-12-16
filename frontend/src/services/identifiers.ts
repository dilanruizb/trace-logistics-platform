import { apiClient, toQueryString } from "@/services/api-client"
import type {
  IdentifierCreate,
  IdentifierUpdate,
  LookupResponse,
  ProductIdentifier,
} from "@/types/identifiers"

interface ReadOptions {
  signal?: AbortSignal
}

/** `GET /products/{id}/identifiers` [products.read]. */
export function listProductIdentifiers(
  productId: string,
  params: { is_active?: boolean } = {},
  options: ReadOptions = {}
): Promise<ProductIdentifier[]> {
  const query = toQueryString({ is_active: params.is_active })
  return apiClient.get<ProductIdentifier[]>(
    `/products/${encodeURIComponent(productId)}/identifiers${query}`,
    { signal: options.signal }
  )
}

/** `POST /products/{id}/identifiers` [identifiers.manage]. */
export function createIdentifier(
  productId: string,
  body: IdentifierCreate
): Promise<ProductIdentifier> {
  return apiClient.post<ProductIdentifier>(
    `/products/${encodeURIComponent(productId)}/identifiers`,
    body
  )
}

/** `PATCH /identifiers/{id}` [identifiers.manage]: principal, activo y observaciones. */
export function updateIdentifier(id: string, body: IdentifierUpdate): Promise<ProductIdentifier> {
  return apiClient.patch<ProductIdentifier>(`/identifiers/${encodeURIComponent(id)}`, body)
}

/**
 * `GET /identifiers/lookup?code=` [products.read]: búsqueda por código para lectores. Busca en
 * identificadores, SKU, código interno, lotes y series dentro del alcance del usuario.
 */
export function lookupCode(
  code: string,
  params: { customer_id?: string } = {},
  options: ReadOptions = {}
): Promise<LookupResponse> {
  const query = toQueryString({ code, customer_id: params.customer_id })
  return apiClient.get<LookupResponse>(`/identifiers/lookup${query}`, { signal: options.signal })
}
