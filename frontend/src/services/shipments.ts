import { apiClient, apiDownload, toQueryString, type DownloadedFile } from "@/services/api-client"
import type { Page } from "@/types/api"
import type {
  Dispatch,
  DispatchConfirmBody,
  DispatchCreate,
  DispatchDocument,
  DispatchDocumentType,
  DispatchListParams,
  DispatchManifest,
  PackageBody,
  Shipment,
  ShipmentCreate,
  ShipmentListParams,
  ShipmentReturnBody,
  ShipmentUpdate,
  TrackingEvent,
  TrackingEventBody,
} from "@/types/shipments"

interface ReadOptions {
  signal?: AbortSignal
}

const shipmentBase = (id: string) => `/shipments/${encodeURIComponent(id)}`
const dispatchBase = (id: string) => `/dispatches/${encodeURIComponent(id)}`

/** `GET /shipments` [shipments.read]. */
export function listShipments(
  params: ShipmentListParams = {},
  options: ReadOptions = {}
): Promise<Page<Shipment>> {
  const query = toQueryString({
    page: params.page,
    page_size: params.page_size,
    q: params.q?.trim(),
    customer_id: params.customer_id,
    warehouse_id: params.warehouse_id,
    order_id: params.order_id,
    carrier_id: params.carrier_id,
    status: params.status,
    dispatch_id: params.dispatch_id,
    date_from: params.date_from,
    date_to: params.date_to,
    delivery_state: params.delivery_state,
  })
  return apiClient.get<Page<Shipment>>(`/shipments${query}`, { signal: options.signal })
}

/** `GET /shipments/{id}` [shipments.read]. */
export function getShipment(id: string, options: ReadOptions = {}): Promise<Shipment> {
  return apiClient.get<Shipment>(shipmentBase(id), { signal: options.signal })
}

/** `GET /shipments/by-tracking/{tracking_code}` [shipments.read]. */
export function getShipmentByTracking(code: string, options: ReadOptions = {}): Promise<Shipment> {
  return apiClient.get<Shipment>(`/shipments/by-tracking/${encodeURIComponent(code)}`, {
    signal: options.signal,
  })
}

/** `POST /orders/{order_id}/shipments` [shipments.manage]. */
export function createShipment(orderId: string, body: ShipmentCreate): Promise<Shipment> {
  return apiClient.post<Shipment>(`/orders/${encodeURIComponent(orderId)}/shipments`, body)
}

/** `PATCH /shipments/{id}` [shipments.manage]. */
export function updateShipment(id: string, body: ShipmentUpdate): Promise<Shipment> {
  return apiClient.patch<Shipment>(shipmentBase(id), body)
}

/** `POST /shipments/{id}/mark-ready`: `PENDING` → `READY`. */
export function markShipmentReady(id: string): Promise<Shipment> {
  return apiClient.post<Shipment>(`${shipmentBase(id)}/mark-ready`)
}

/** `POST /shipments/{id}/reopen`: `READY` → `PENDING`. */
export function reopenShipment(id: string): Promise<Shipment> {
  return apiClient.post<Shipment>(`${shipmentBase(id)}/reopen`)
}

/** `POST /shipments/{id}/cancel`. */
export function cancelShipment(id: string, reason: string): Promise<Shipment> {
  return apiClient.post<Shipment>(`${shipmentBase(id)}/cancel`, { reason })
}

/** `POST /shipments/{id}/return`. */
export function returnShipment(id: string, body: ShipmentReturnBody): Promise<Shipment> {
  return apiClient.post<Shipment>(`${shipmentBase(id)}/return`, body)
}

/** `POST /shipments/{id}/packages` (solo con el envío `PENDING`). */
export function createPackage(shipmentId: string, body: PackageBody): Promise<unknown> {
  return apiClient.post(`${shipmentBase(shipmentId)}/packages`, body)
}

/** `PATCH /shipments/{id}/packages/{package_id}`. */
export function updatePackage(
  shipmentId: string,
  packageId: string,
  body: Partial<PackageBody>
): Promise<unknown> {
  return apiClient.patch(
    `${shipmentBase(shipmentId)}/packages/${encodeURIComponent(packageId)}`,
    body
  )
}

/** `POST /shipments/{id}/packages/{package_id}/remove`. */
export function removePackage(shipmentId: string, packageId: string): Promise<unknown> {
  return apiClient.post(
    `${shipmentBase(shipmentId)}/packages/${encodeURIComponent(packageId)}/remove`
  )
}

/** `GET /shipments/{id}/tracking`: eventos en orden cronológico. */
export function getTracking(
  id: string,
  options: ReadOptions = {}
): Promise<{ items: TrackingEvent[] }> {
  return apiClient.get<{ items: TrackingEvent[] }>(`${shipmentBase(id)}/tracking`, {
    signal: options.signal,
  })
}

/** `POST /shipments/{id}/tracking-events` [shipments.track]. */
export function createTrackingEvent(id: string, body: TrackingEventBody): Promise<TrackingEvent> {
  return apiClient.post<TrackingEvent>(`${shipmentBase(id)}/tracking-events`, body)
}

// --- Despachos ------------------------------------------------------------------------------

/** `GET /dispatches` [shipments.read, solo internos]. */
export function listDispatches(
  params: DispatchListParams = {},
  options: ReadOptions = {}
): Promise<Page<Dispatch>> {
  const query = toQueryString({
    page: params.page,
    page_size: params.page_size,
    q: params.q?.trim(),
    warehouse_id: params.warehouse_id,
    carrier_id: params.carrier_id,
    status: params.status,
    date_from: params.date_from,
    date_to: params.date_to,
  })
  return apiClient.get<Page<Dispatch>>(`/dispatches${query}`, { signal: options.signal })
}

/** `GET /dispatches/{id}`. */
export function getDispatch(id: string, options: ReadOptions = {}): Promise<Dispatch> {
  return apiClient.get<Dispatch>(dispatchBase(id), { signal: options.signal })
}

/** `POST /dispatches` [shipments.manage]. */
export function createDispatch(body: DispatchCreate): Promise<Dispatch> {
  return apiClient.post<Dispatch>("/dispatches", body)
}

/** `POST /dispatches/{id}/shipments` (solo `OPEN`). */
export function addDispatchShipments(id: string, shipmentIds: string[]): Promise<Dispatch> {
  return apiClient.post<Dispatch>(`${dispatchBase(id)}/shipments`, { shipment_ids: shipmentIds })
}

/** `POST /dispatches/{id}/shipments/{shipment_id}/remove` (solo `OPEN`). */
export function removeDispatchShipment(id: string, shipmentId: string): Promise<Dispatch> {
  return apiClient.post<Dispatch>(
    `${dispatchBase(id)}/shipments/${encodeURIComponent(shipmentId)}/remove`
  )
}

/** `POST /dispatches/{id}/confirm`. */
export function confirmDispatch(id: string, body: DispatchConfirmBody): Promise<Dispatch> {
  return apiClient.post<Dispatch>(`${dispatchBase(id)}/confirm`, body)
}

/** `POST /dispatches/{id}/cancel` (solo `OPEN`). */
export function cancelDispatch(id: string, reason: string): Promise<Dispatch> {
  return apiClient.post<Dispatch>(`${dispatchBase(id)}/cancel`, { reason })
}

/** `POST /dispatches/{id}/documents` (multipart: `file`, `document_type`, `description`). */
export function uploadDispatchDocument(
  id: string,
  file: File,
  documentType: DispatchDocumentType,
  description?: string | null
): Promise<DispatchDocument> {
  const form = new FormData()
  form.append("file", file, file.name)
  form.append("document_type", documentType)
  if (description) form.append("description", description)
  return apiClient.post<DispatchDocument>(`${dispatchBase(id)}/documents`, form)
}

/** `GET /dispatches/{id}/documents/{document_id}/download`. */
export function downloadDispatchDocument(id: string, documentId: string): Promise<DownloadedFile> {
  return apiDownload(`${dispatchBase(id)}/documents/${encodeURIComponent(documentId)}/download`)
}

/** `GET /dispatches/{id}/manifest`: datos para imprimir. */
export function getDispatchManifest(
  id: string,
  options: ReadOptions = {}
): Promise<DispatchManifest> {
  return apiClient.get<DispatchManifest>(`${dispatchBase(id)}/manifest`, {
    signal: options.signal,
  })
}
