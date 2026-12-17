/**
 * Contratos de transportistas, envíos, paquetes, despachos y seguimiento (Etapa 6:
 * `/carriers`, `/shipments`, `/dispatches`). Cantidades y pesos como string decimal.
 * Ver `docs/etapa6-despachos-contrato.md`.
 */
import type { PageParams } from "@/types/api"
import type { AuditFields, UserRef } from "@/types/common"
import type { Destination } from "@/types/requests"

// --- Transportistas -------------------------------------------------------------------------

export const INTEGRATION_TYPES = ["MANUAL", "API"] as const
export type IntegrationType = (typeof INTEGRATION_TYPES)[number]

export const SERVICE_TYPES = ["STANDARD", "EXPRESS", "SAME_DAY", "FREIGHT", "PICKUP_POINT"] as const
export type ServiceType = (typeof SERVICE_TYPES)[number]

export interface CarrierService {
  id: string
  code: string
  name: string
  service_type: ServiceType
  max_weight_kg: string | null
  max_packages: number | null
  is_active: boolean
}

export interface CarrierContact {
  id: string
  name: string
  role: string | null
  email: string | null
  phone: string | null
  is_primary: boolean
}

export interface CarrierCoverage {
  id?: string
  country_code: string
  /** `null` = todo el país. */
  province: string | null
  postal_code_from: string | null
  postal_code_to: string | null
  /** `null` = todos los servicios. */
  service_id: string | null
}

export interface Carrier extends AuditFields {
  id: string
  code: string
  name: string
  trade_name: string | null
  tax_id: string | null
  email: string | null
  phone: string | null
  address: string | null
  city: string | null
  province: string | null
  country_code: string
  website: string | null
  notes: string | null
  integration_type: IntegrationType
  /** Plantilla con `{tracking}`. */
  tracking_url_template: string | null
  is_active: boolean
  services: CarrierService[]
  contacts: CarrierContact[]
  coverage: CarrierCoverage[]
  users_count: number
}

export interface CarrierListParams extends PageParams {
  q?: string
  is_active?: boolean
  province?: string
}

export interface CarrierCreate {
  code: string
  name: string
  trade_name?: string | null
  tax_id?: string | null
  email?: string | null
  phone?: string | null
  address?: string | null
  city?: string | null
  province?: string | null
  country_code?: string
  website?: string | null
  notes?: string | null
  integration_type?: IntegrationType
  tracking_url_template?: string | null
}

/** `code` es inmutable. */
export type CarrierUpdate = Partial<Omit<CarrierCreate, "code">>

export interface CarrierServiceBody {
  code?: string
  name?: string
  service_type?: ServiceType
  max_weight_kg?: string | null
  max_packages?: number | null
  is_active?: boolean
}

export interface CarrierContactBody {
  name?: string
  role?: string | null
  email?: string | null
  phone?: string | null
  is_primary?: boolean
}

export interface CoverageBody {
  country_code: string
  province: string | null
  postal_code_from: string | null
  postal_code_to: string | null
  service_id: string | null
}

export interface CoverageCheckParams {
  country_code?: string
  province?: string
  postal_code?: string
  service_id?: string
}

export interface CoverageCheckResult {
  covered: boolean
  matches: CarrierCoverage[]
}

// --- Envíos ---------------------------------------------------------------------------------

export const SHIPMENT_STATUSES = [
  "PENDING",
  "READY",
  "DISPATCHED",
  "IN_TRANSIT",
  "OUT_FOR_DELIVERY",
  "DELIVERED",
  "FAILED_DELIVERY",
  "RETURNED",
  "CANCELLED",
] as const
export type ShipmentStatus = (typeof SHIPMENT_STATUSES)[number]

export const PACKAGE_TYPES = ["BOX", "PALLET", "ENVELOPE", "BAG", "OTHER"] as const
export type PackageType = (typeof PACKAGE_TYPES)[number]

export interface PackageItem {
  id: string
  order_line_id: string
  product_id: string
  product_sku: string
  product_name: string
  lot_id: string | null
  lot_code: string | null
  serial_id: string | null
  serial_number: string | null
  quantity: string
}

export interface ShipmentPackage {
  id: string
  number: string
  shipment_id: string
  package_type: PackageType
  weight_kg: string
  length_cm: string | null
  width_cm: string | null
  height_cm: string | null
  volume_m3: string | null
  label: string | null
  items: PackageItem[]
}

export interface ShipmentItemSummary {
  order_line_id: string
  product_id: string
  product_sku: string
  product_name: string
  quantity: string
}

export interface Shipment extends AuditFields {
  id: string
  number: string
  tracking_code: string
  external_reference: string | null
  order_id: string
  order_number: string
  customer_id: string
  customer_name: string
  warehouse_id: string
  warehouse_code: string
  carrier_id: string | null
  carrier_name: string | null
  carrier_service_id: string | null
  carrier_service_name: string | null
  status: ShipmentStatus
  destination: Destination | null
  dispatch_id: string | null
  dispatch_number: string | null
  dispatched_at: string | null
  total_weight_kg: string
  packages_count: number
  notes: string | null
  cancelled_reason: string | null
  packages: ShipmentPackage[]
  items_summary: ShipmentItemSummary[]
  tracking_url: string | null
  /**
   * Resumen de entregas (Etapa 7, `GET /shipments`). Opcionales: el detalle de un envío
   * (`GET /shipments/{id}`) puede no traerlos; la pantalla de entrega usa `GET /shipments/{id}/delivery`.
   */
  delivered_quantity?: string
  pending_quantity?: string
  delivery_attempts_count?: number
  /** Fecha `YYYY-MM-DD` de la reprogramación vigente. */
  scheduled_for?: string | null
}

export interface ShipmentListParams extends PageParams {
  q?: string
  customer_id?: string
  warehouse_id?: string
  order_id?: string
  carrier_id?: string
  status?: ShipmentStatus
  dispatch_id?: string
  date_from?: string
  date_to?: string
  /** `pending` = en reparto o con entrega fallida/parcial y cantidad pendiente (Etapa 7). */
  delivery_state?: "pending"
}

/** Cuerpo de `POST /orders/{id}/shipments`. */
export interface ShipmentCreate {
  carrier_id: string
  carrier_service_id: string
  destination: Destination | null
  notes?: string | null
}

/** Cuerpo de `PATCH /shipments/{id}`. */
export interface ShipmentUpdate {
  carrier_id?: string
  carrier_service_id?: string
  destination?: Destination | null
  external_reference?: string | null
  notes?: string | null
}

export interface PackageItemBody {
  order_line_id: string
  lot_id?: string | null
  serial_id?: string | null
  quantity: string
}

export interface PackageBody {
  package_type: PackageType
  weight_kg: string
  length_cm?: string | null
  width_cm?: string | null
  height_cm?: string | null
  label?: string | null
  items: PackageItemBody[]
}

export interface ShipmentReturnBody {
  location_id: string
  reason: string
  notes?: string | null
}

// --- Seguimiento ----------------------------------------------------------------------------

export const TRACKING_EVENT_TYPES = ["STATUS_CHANGE", "NOTE", "EXTERNAL_UPDATE"] as const
export type TrackingEventType = (typeof TRACKING_EVENT_TYPES)[number]

export const TRACKING_SOURCES = ["MANUAL", "CARRIER_USER", "CARRIER_API", "SYSTEM"] as const
export type TrackingSource = (typeof TRACKING_SOURCES)[number]

export interface TrackingEvent {
  id: string
  shipment_id: string
  status: ShipmentStatus
  event_type: TrackingEventType
  occurred_at: string
  /** Ubicación declarada por quien registra el evento: nunca verificada. */
  location_text: string | null
  notes: string | null
  source: TrackingSource
  recorded_by: UserRef | null
  external_event_id: string | null
  created_at: string
}

export interface TrackingEventBody {
  /** `null` = nota sin cambio de estado. */
  status: "IN_TRANSIT" | "OUT_FOR_DELIVERY" | null
  occurred_at?: string | null
  location_text?: string | null
  notes?: string | null
}

// --- Despachos ------------------------------------------------------------------------------

export const DISPATCH_STATUSES = ["OPEN", "CONFIRMED", "CANCELLED"] as const
export type DispatchStatus = (typeof DISPATCH_STATUSES)[number]

export const DISPATCH_DOCUMENT_TYPES = ["REMITO", "GUIA", "MANIFIESTO", "OTRO"] as const
export type DispatchDocumentType = (typeof DISPATCH_DOCUMENT_TYPES)[number]

export interface DispatchDocument {
  id: string
  document_type: DispatchDocumentType
  file_name: string
  content_type?: string
  size_bytes: number
  description: string | null
  uploaded_by: UserRef | null
  uploaded_at: string
}

export interface DispatchShipmentRef {
  id: string
  number: string
  tracking_code: string
  order_number: string
  customer_name: string
  status: ShipmentStatus
  packages_count: number
  total_weight_kg: string
}

export interface Dispatch extends AuditFields {
  id: string
  number: string
  warehouse_id: string
  warehouse_code: string
  carrier_id: string
  carrier_name: string
  scheduled_at: string | null
  status: DispatchStatus
  dispatched_at: string | null
  responsible: UserRef | null
  vehicle_plate: string | null
  driver_name: string | null
  notes: string | null
  shipments: DispatchShipmentRef[]
  total_packages: number
  total_weight_kg: string
  documents: DispatchDocument[]
}

export interface DispatchListParams extends PageParams {
  q?: string
  warehouse_id?: string
  carrier_id?: string
  status?: DispatchStatus
  date_from?: string
  date_to?: string
}

export interface DispatchCreate {
  warehouse_id: string
  carrier_id: string
  scheduled_at?: string | null
  vehicle_plate?: string | null
  driver_name?: string | null
  notes?: string | null
  shipment_ids?: string[]
}

export interface DispatchConfirmBody {
  dispatched_at?: string | null
  notes?: string | null
}

/**
 * `GET /dispatches/{id}/manifest`. El contrato solo dice "datos para imprimir (despacho,
 * transportista, envíos, paquetes, pesos, destinos)": los campos no garantizados son opcionales
 * y la pantalla degrada sin ellos.
 */
export interface ManifestShipment {
  number: string
  tracking_code: string
  order_number?: string
  customer_name?: string
  destination?: Destination | null
  packages_count?: number
  total_weight_kg?: string
  packages?: {
    number: string
    package_type?: PackageType
    weight_kg?: string
    items?: { product_sku: string; product_name: string; quantity: string }[]
  }[]
}

export interface DispatchManifest {
  dispatch: Partial<Dispatch> & { number: string }
  carrier?: { code?: string; name?: string; tax_id?: string | null }
  shipments: ManifestShipment[]
  total_packages?: number
  total_weight_kg?: string
  generated_at?: string
}
