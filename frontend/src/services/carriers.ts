import { apiClient, toQueryString } from "@/services/api-client"
import type { Page } from "@/types/api"
import type {
  Carrier,
  CarrierContactBody,
  CarrierCreate,
  CarrierListParams,
  CarrierService,
  CarrierServiceBody,
  CarrierUpdate,
  CoverageBody,
  CoverageCheckParams,
  CoverageCheckResult,
} from "@/types/shipments"

interface ReadOptions {
  signal?: AbortSignal
}

const base = (id: string) => `/carriers/${encodeURIComponent(id)}`

/** `GET /carriers` [carriers.read]. */
export function listCarriers(
  params: CarrierListParams = {},
  options: ReadOptions = {}
): Promise<Page<Carrier>> {
  const query = toQueryString({
    page: params.page,
    page_size: params.page_size,
    q: params.q?.trim(),
    is_active: params.is_active,
    province: params.province?.trim(),
  })
  return apiClient.get<Page<Carrier>>(`/carriers${query}`, { signal: options.signal })
}

/** `GET /carriers/{id}` [carriers.read]. */
export function getCarrier(id: string, options: ReadOptions = {}): Promise<Carrier> {
  return apiClient.get<Carrier>(base(id), { signal: options.signal })
}

/** `POST /carriers` [carriers.manage]. */
export function createCarrier(body: CarrierCreate): Promise<Carrier> {
  return apiClient.post<Carrier>("/carriers", body)
}

/** `PATCH /carriers/{id}` [carriers.manage] (el código no cambia). */
export function updateCarrier(id: string, body: CarrierUpdate): Promise<Carrier> {
  return apiClient.patch<Carrier>(base(id), body)
}

/** `POST /carriers/{id}/disable|enable` [carriers.manage]. */
export function setCarrierActive(id: string, active: boolean): Promise<Carrier> {
  return apiClient.post<Carrier>(`${base(id)}/${active ? "enable" : "disable"}`)
}

/** `POST /carriers/{id}/services` [carriers.manage]. */
export function createCarrierService(
  id: string,
  body: CarrierServiceBody
): Promise<CarrierService> {
  return apiClient.post<CarrierService>(`${base(id)}/services`, body)
}

/** `PATCH /carriers/{id}/services/{service_id}` [carriers.manage] (sin borrado: `is_active`). */
export function updateCarrierService(
  id: string,
  serviceId: string,
  body: CarrierServiceBody
): Promise<CarrierService> {
  return apiClient.patch<CarrierService>(
    `${base(id)}/services/${encodeURIComponent(serviceId)}`,
    body
  )
}

/** `POST /carriers/{id}/contacts` [carriers.manage]. */
export function createCarrierContact(id: string, body: CarrierContactBody): Promise<unknown> {
  return apiClient.post(`${base(id)}/contacts`, body)
}

/** `PATCH /carriers/{id}/contacts/{contact_id}` [carriers.manage]. */
export function updateCarrierContact(
  id: string,
  contactId: string,
  body: CarrierContactBody
): Promise<unknown> {
  return apiClient.patch(`${base(id)}/contacts/${encodeURIComponent(contactId)}`, body)
}

/** `POST /carriers/{id}/contacts/{contact_id}/remove` [carriers.manage]. */
export function removeCarrierContact(id: string, contactId: string): Promise<unknown> {
  return apiClient.post(`${base(id)}/contacts/${encodeURIComponent(contactId)}/remove`)
}

/** `PUT /carriers/{id}/coverage` [carriers.manage]: reemplaza la lista completa. */
export function replaceCarrierCoverage(id: string, coverage: CoverageBody[]): Promise<unknown> {
  return apiClient.put(`${base(id)}/coverage`, { coverage })
}

/** `GET /carriers/{id}/covers` [carriers.read]. */
export function checkCarrierCoverage(
  id: string,
  params: CoverageCheckParams,
  options: ReadOptions = {}
): Promise<CoverageCheckResult> {
  const query = toQueryString({
    country_code: params.country_code?.trim(),
    province: params.province?.trim(),
    postal_code: params.postal_code?.trim(),
    service_id: params.service_id,
  })
  return apiClient.get<CoverageCheckResult>(`${base(id)}/covers${query}`, {
    signal: options.signal,
  })
}
