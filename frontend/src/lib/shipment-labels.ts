import type {
  DispatchDocumentType,
  DispatchStatus,
  IntegrationType,
  PackageType,
  ServiceType,
  ShipmentStatus,
  TrackingEventType,
  TrackingSource,
} from "@/types/shipments"

export const SHIPMENT_STATUS_LABELS: Record<ShipmentStatus, string> = {
  PENDING: "Pendiente de despacho",
  READY: "Preparado",
  DISPATCHED: "Despachado",
  IN_TRANSIT: "En tránsito",
  OUT_FOR_DELIVERY: "En reparto",
  DELIVERED: "Entregado",
  FAILED_DELIVERY: "Entrega fallida",
  RETURNED: "Devuelto",
  CANCELLED: "Cancelado",
}

export const DISPATCH_STATUS_LABELS: Record<DispatchStatus, string> = {
  OPEN: "Abierto",
  CONFIRMED: "Confirmado",
  CANCELLED: "Cancelado",
}

export const INTEGRATION_LABELS: Record<IntegrationType, string> = {
  MANUAL: "Manual",
  API: "API",
}

export const SERVICE_TYPE_LABELS: Record<ServiceType, string> = {
  STANDARD: "Estándar",
  EXPRESS: "Express",
  SAME_DAY: "Mismo día",
  FREIGHT: "Carga",
  PICKUP_POINT: "Punto de retiro",
}

export const PACKAGE_TYPE_LABELS: Record<PackageType, string> = {
  BOX: "Caja",
  PALLET: "Pallet",
  ENVELOPE: "Sobre",
  BAG: "Bolsa",
  OTHER: "Otro",
}

export const DOCUMENT_TYPE_LABELS: Record<DispatchDocumentType, string> = {
  REMITO: "Remito",
  GUIA: "Guía",
  MANIFIESTO: "Manifiesto",
  OTRO: "Otro",
}

export const TRACKING_EVENT_TYPE_LABELS: Record<TrackingEventType, string> = {
  STATUS_CHANGE: "Cambio de estado",
  NOTE: "Nota",
  EXTERNAL_UPDATE: "Actualización del transportista",
}

export const TRACKING_SOURCE_LABELS: Record<TrackingSource, string> = {
  MANUAL: "Carga manual",
  CARRIER_USER: "Usuario del transportista",
  CARRIER_API: "Integración del transportista",
  SYSTEM: "Sistema",
}

/** Peso en kg con formato local ("12,5 kg"). */
export function formatWeight(value: string | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—"
  const number = Number(value)
  if (!Number.isFinite(number)) return value
  return `${number.toLocaleString("es-AR", { maximumFractionDigits: 3 })} kg`
}
