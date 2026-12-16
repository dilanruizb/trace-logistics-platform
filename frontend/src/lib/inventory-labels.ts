import type {
  DiscrepancyResolution,
  DiscrepancyStatus,
  DiscrepancyType,
} from "@/types/discrepancies"
import type { MovementType, StockStatus } from "@/types/inventory"
import type { LocationType, SpecialPurpose } from "@/types/locations"
import type { ReceiptOrderStatus } from "@/types/receipts"
import type { ReservationStatus } from "@/types/reservations"
import type { TransferStatus } from "@/types/transfers"

export const LOCATION_TYPE_LABELS: Record<LocationType, string> = {
  ZONE: "Sector",
  AISLE: "Pasillo",
  SHELF: "Estantería",
  RACK: "Rack",
  LEVEL: "Nivel",
  POSITION: "Posición",
  SPECIAL: "Ubicación especial",
}

export const SPECIAL_PURPOSE_LABELS: Record<SpecialPurpose, string> = {
  RECEIVING: "Recepción",
  INSPECTION: "Inspección",
  QUARANTINE: "Cuarentena",
  DAMAGED: "Dañados",
  DISPATCH: "Despacho",
  RETURNS: "Devoluciones",
}

export const STOCK_STATUS_LABELS: Record<StockStatus, string> = {
  AVAILABLE: "Disponible",
  BLOCKED: "Bloqueada",
  INSPECTION: "En inspección",
  IN_TRANSIT: "En tránsito",
}

export const MOVEMENT_TYPE_LABELS: Record<MovementType, string> = {
  RECEIPT: "Ingreso",
  ISSUE: "Egreso",
  ADJUSTMENT: "Ajuste",
  RELOCATION: "Cambio de ubicación",
  STATUS_CHANGE: "Cambio de estado",
  TRANSFER_OUT: "Transferencia (salida)",
  TRANSFER_IN: "Transferencia (entrada)",
  REVERSAL: "Reversión",
}

export const RECEIPT_ORDER_STATUS_LABELS: Record<ReceiptOrderStatus, string> = {
  OPEN: "Abierta",
  PARTIALLY_RECEIVED: "Recibida parcialmente",
  RECEIVED: "Recibida",
  CLOSED: "Cerrada",
  CANCELLED: "Cancelada",
}

export const DISCREPANCY_TYPE_LABELS: Record<DiscrepancyType, string> = {
  SHORTAGE: "Faltante",
  OVERAGE: "Sobrante",
  DAMAGED: "Dañado",
  UNEXPECTED_PRODUCT: "Producto no esperado",
}

export const DISCREPANCY_STATUS_LABELS: Record<DiscrepancyStatus, string> = {
  OPEN: "Abierta",
  RESOLVED: "Resuelta",
}

export const DISCREPANCY_RESOLUTION_LABELS: Record<DiscrepancyResolution, string> = {
  RELEASE_TO_AVAILABLE: "Liberar a disponible",
  KEEP_BLOCKED: "Mantener bloqueada",
  RETURN_TO_SUPPLIER: "Devolver al proveedor",
  WRITE_OFF: "Dar de baja",
  ACCEPT_SHORTAGE: "Aceptar faltante",
}

export const TRANSFER_STATUS_LABELS: Record<TransferStatus, string> = {
  IN_TRANSIT: "En tránsito",
  RECEIVED: "Recibida",
  CANCELLED: "Cancelada",
}

export const RESERVATION_STATUS_LABELS: Record<ReservationStatus, string> = {
  ACTIVE: "Activa",
  RELEASED: "Liberada",
  CONSUMED: "Consumida",
}
