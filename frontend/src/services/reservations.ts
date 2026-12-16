import { apiClient, toQueryString } from "@/services/api-client"
import type { Page } from "@/types/api"
import type {
  Reservation,
  ReservationAction,
  ReservationCreate,
  ReservationListParams,
} from "@/types/reservations"

interface ReadOptions {
  signal?: AbortSignal
}

const base = (id: string) => `/inventory/reservations/${encodeURIComponent(id)}`

/** `GET /inventory/reservations` [inventory.read]. */
export function listReservations(
  params: ReservationListParams = {},
  options: ReadOptions = {}
): Promise<Page<Reservation>> {
  const query = toQueryString({
    page: params.page,
    page_size: params.page_size,
    customer_id: params.customer_id,
    warehouse_id: params.warehouse_id,
    product_id: params.product_id,
    status: params.status,
    reference_type: params.reference_type?.trim(),
    reference_id: params.reference_id?.trim(),
  })
  return apiClient.get<Page<Reservation>>(`/inventory/reservations${query}`, {
    signal: options.signal,
  })
}

/** `GET /inventory/reservations/{id}` [inventory.read]. */
export function getReservation(id: string, options: ReadOptions = {}): Promise<Reservation> {
  return apiClient.get<Reservation>(base(id), { signal: options.signal })
}

/** `POST /inventory/reservations` [inventory.reserve]: asigna existencia por FEFO. */
export function createReservation(body: ReservationCreate): Promise<Reservation> {
  return apiClient.post<Reservation>("/inventory/reservations", body)
}

/** `POST /inventory/reservations/{id}/release` [inventory.reserve]. */
export function releaseReservation(id: string, body: ReservationAction): Promise<Reservation> {
  return apiClient.post<Reservation>(`${base(id)}/release`, body)
}

/** `POST /inventory/reservations/{id}/consume` [inventory.reserve]: egresa lo reservado. */
export function consumeReservation(id: string, body: ReservationAction): Promise<Reservation> {
  return apiClient.post<Reservation>(`${base(id)}/consume`, body)
}
