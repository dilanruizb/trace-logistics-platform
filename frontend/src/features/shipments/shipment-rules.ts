import type { Me } from "@/types/auth"
import type { OrderLine } from "@/types/orders"
import type {
  Shipment,
  ShipmentItemSummary,
  ShipmentStatus,
  ShipmentPackage,
} from "@/types/shipments"

/** Estados desde los que se puede registrar un evento de seguimiento (nota o cambio de estado). */
const TRACKABLE: readonly ShipmentStatus[] = [
  "DISPATCHED",
  "IN_TRANSIT",
  "OUT_FOR_DELIVERY",
  "FAILED_DELIVERY",
]

/** Estados desde los que se puede devolver el envío. */
const RETURNABLE: readonly ShipmentStatus[] = [
  "DISPATCHED",
  "IN_TRANSIT",
  "OUT_FOR_DELIVERY",
  "FAILED_DELIVERY",
]

/** Próximo estado que se puede registrar con un evento de seguimiento, según el actual. */
const EVENT_TRANSITIONS: Partial<Record<ShipmentStatus, "IN_TRANSIT" | "OUT_FOR_DELIVERY">> = {
  DISPATCHED: "IN_TRANSIT",
  IN_TRANSIT: "OUT_FOR_DELIVERY",
  OUT_FOR_DELIVERY: "IN_TRANSIT",
}

export interface ShipmentCapabilities {
  /** `shipments.manage` de un usuario interno. */
  canManage: boolean
  /** `shipments.track`. */
  canTrack: boolean
}

export interface ShipmentActions {
  markReady: boolean
  reopen: boolean
  cancel: boolean
  return: boolean
  /** Alta, edición y baja de paquetes, y edición de destino y transportista. */
  editPackages: boolean
  /** La referencia externa (guía del transportista) se carga desde `READY`. */
  editReference: boolean
  addEvent: boolean
  /** Estados a los que un evento puede llevar el envío (además de la nota). */
  eventStatuses: ("IN_TRANSIT" | "OUT_FOR_DELIVERY")[]
}

/**
 * Acciones disponibles según el estado del envío y los permisos (transiciones del contrato).
 * Es una ayuda visual: el backend valida cada transición (`409 invalid_shipment_transition`).
 */
export function shipmentActions(
  status: ShipmentStatus,
  { canManage, canTrack }: ShipmentCapabilities
): ShipmentActions {
  const next = EVENT_TRANSITIONS[status]
  const addEvent = canTrack && TRACKABLE.includes(status)
  return {
    markReady: canManage && status === "PENDING",
    reopen: canManage && status === "READY",
    cancel: canManage && (status === "PENDING" || status === "READY"),
    return: canManage && RETURNABLE.includes(status),
    editPackages: canManage && status === "PENDING",
    editReference: canManage && status !== "PENDING" && status !== "CANCELLED",
    addEvent,
    eventStatuses: addEvent && next ? [next] : [],
  }
}

/** `true` si el usuario es de un transportista (campo `carrier` o rol `CARRIER`). */
export function isCarrierUser(user: Pick<Me, "carrier" | "roles"> | null): boolean {
  if (!user) return false
  return Boolean(user.carrier) || user.roles.some((role) => role.name === "CARRIER")
}

/**
 * Cantidad empacable por línea de pedido: preparado − ya enviado − empacado en otros envíos no
 * cancelados y no despachados − ya empacado en este envío. Es una estimación para guiar la carga:
 * el backend es quien manda (`409 quantity_exceeds_packable`, con `details.packable`).
 */
export function packableByLine(
  lines: readonly OrderLine[],
  otherOpenShipments: readonly Pick<Shipment, "items_summary" | "status">[],
  currentPackages: readonly ShipmentPackage[]
): Record<string, number> {
  const taken = new Map<string, number>()
  const add = (lineId: string, quantity: string) =>
    taken.set(lineId, (taken.get(lineId) ?? 0) + Number(quantity))
  for (const shipment of otherOpenShipments) {
    // Despachados o posteriores ya están en `shipped_quantity`.
    if (shipment.status !== "PENDING" && shipment.status !== "READY") continue
    shipment.items_summary.forEach((item: ShipmentItemSummary) =>
      add(item.order_line_id, item.quantity)
    )
  }
  for (const pack of currentPackages) {
    pack.items.forEach((item) => add(item.order_line_id, item.quantity))
  }
  return Object.fromEntries(
    lines.map((line) => {
      const free =
        Number(line.picked_quantity) - Number(line.shipped_quantity) - (taken.get(line.id) ?? 0)
      return [line.id, Math.max(0, Math.round(free * 1000) / 1000)]
    })
  )
}

/** Envíos que se pueden agregar a un despacho: preparados, del depósito y transportista, libres. */
export function compatibleShipments<T extends Shipment>(
  shipments: readonly T[],
  warehouseId: string,
  carrierId: string
): T[] {
  return shipments.filter(
    (shipment) =>
      shipment.status === "READY" &&
      shipment.warehouse_id === warehouseId &&
      shipment.carrier_id === carrierId &&
      shipment.dispatch_id === null
  )
}

/** Un enlace de seguimiento externo solo se muestra si es http(s). */
export function safeTrackingUrl(url: string | null | undefined): string | null {
  if (!url) return null
  try {
    const parsed = new URL(url)
    return parsed.protocol === "https:" || parsed.protocol === "http:" ? parsed.toString() : null
  } catch {
    return null
  }
}
