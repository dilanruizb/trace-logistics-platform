import {
  ArrowRightLeft,
  BadgeCheck,
  BookmarkCheck,
  Circle,
  ClipboardList,
  MapPinCheck,
  PackageCheck,
  PackageOpen,
  PackageSearch,
  TriangleAlert,
  Truck,
  Undo2,
  type LucideIcon,
} from "lucide-react"

import type {
  AuditActorType,
  AuditOperation,
  AuditSource,
  TimelineKind,
  TraceSearchResult,
  TrajectorySubject,
} from "@/types/audit"

export const AUDIT_OPERATION_LABELS: Record<AuditOperation, string> = {
  INSERT: "Alta",
  UPDATE: "Modificación",
}

export const AUDIT_SOURCE_LABELS: Record<AuditSource, string> = {
  API: "API",
  CLI: "Línea de comandos",
  WEBHOOK: "Webhook",
  MIGRATION: "Migración",
  UNKNOWN: "Origen desconocido",
}

export const AUDIT_ACTOR_TYPE_LABELS: Record<AuditActorType, string> = {
  USER: "Usuario",
  CARRIER_API: "API de transportista",
  SYSTEM: "Sistema",
}

/** Tipo de entidad auditada (nombre de tabla) ⇒ ruta del detalle, cuando existe una pantalla. */
const ENTITY_ROUTES: Record<string, string> = {
  orders: "/pedidos",
  shipments: "/envios",
  receipts: "/recepciones",
  receipt_orders: "/ordenes-recepcion",
  products: "/productos",
  customers: "/clientes",
  incidents: "/incidencias",
  carriers: "/transportistas",
  warehouses: "/depositos",
  inventory_movements: "/movimientos",
  inventory_reservations: "/reservas",
}

export function entityPath(entityType: string, entityId: string): string | null {
  const base = ENTITY_ROUTES[entityType]
  return base ? `${base}/${encodeURIComponent(entityId)}` : null
}

/** Valores de `kind` de la línea de tiempo en la URL (español) ⇒ valor de la API. */
export const TIMELINE_ROUTE_KINDS: Record<string, TimelineKind> = {
  pedido: "order",
  recepcion: "receipt",
  envio: "shipment",
}

export const TIMELINE_KIND_LABELS: Record<TimelineKind, string> = {
  order: "Pedido",
  receipt: "Recepción",
  shipment: "Envío",
}

export const TIMELINE_DOCUMENT_ROUTES: Record<TimelineKind, string> = {
  order: "/pedidos",
  receipt: "/recepciones",
  shipment: "/envios",
}

export const TIMELINE_ROUTE_BY_KIND: Record<TimelineKind, string> = {
  order: "pedido",
  receipt: "recepcion",
  shipment: "envio",
}

export const SUBJECT_ROUTES: Record<TrajectorySubject, string> = {
  product: "productos",
  lot: "lotes",
  serial: "series",
}

export const SUBJECT_LABELS: Record<TrajectorySubject, string> = {
  product: "Producto",
  lot: "Lote",
  serial: "Número de serie",
}

/** Ruta de trayectoria de un producto, lote o serie. */
export function trajectoryPath(subject: TrajectorySubject, id: string): string {
  return `/trazabilidad/${SUBJECT_ROUTES[subject]}/${encodeURIComponent(id)}`
}

/** Ruta de la línea de tiempo de un pedido, recepción o envío. */
export function timelinePath(kind: TimelineKind, id: string): string {
  return `/trazabilidad/${TIMELINE_ROUTE_BY_KIND[kind]}/${encodeURIComponent(id)}`
}

/** Etiquetas del tipo de referencia de un evento (valores en mayúsculas, a confirmar). */
export const REF_TYPE_LABELS: Record<string, string> = {
  ORDER: "Pedido",
  SHIPMENT: "Envío",
  RECEIPT: "Recepción",
  RECEIPT_ORDER: "Orden de recepción",
  RECEIPT_DISCREPANCY: "Discrepancia",
  INCIDENT: "Incidencia",
  MOVEMENT: "Movimiento",
  INVENTORY_MOVEMENT: "Movimiento",
  RESERVATION: "Reserva",
  REQUEST: "Solicitud",
  PICKING_ORDER: "Orden de preparación",
  DISPATCH: "Despacho",
  DELIVERY_ATTEMPT: "Intento de entrega",
  PRODUCT: "Producto",
  LOT: "Lote",
  SERIAL: "Número de serie",
}

/** Ruta del registro referenciado por un evento, o `null` si no hay pantalla accesible. */
export function refPath(type: string, id: string, options: { isExternal: boolean }): string | null {
  const encoded = encodeURIComponent(id)
  switch (type.toUpperCase()) {
    case "ORDER":
      return `/pedidos/${encoded}`
    case "SHIPMENT":
      return `/envios/${encoded}`
    case "RECEIPT":
      return `/recepciones/${encoded}`
    case "RECEIPT_ORDER":
      return `/ordenes-recepcion/${encoded}`
    case "INCIDENT":
      return `/incidencias/${encoded}`
    case "MOVEMENT":
    case "INVENTORY_MOVEMENT":
      return `/movimientos/${encoded}`
    case "RESERVATION":
      return `/reservas/${encoded}`
    case "REQUEST":
      return `/solicitudes/${encoded}`
    case "PRODUCT":
      return `/productos/${encoded}`
    case "LOT":
      return `/trazabilidad/lotes/${encoded}`
    case "SERIAL":
      return `/trazabilidad/series/${encoded}`
    case "PICKING_ORDER":
      return options.isExternal ? null : `/preparacion/${encoded}`
    case "DISPATCH":
      return options.isExternal ? null : `/despachos/${encoded}`
    default:
      return null
  }
}

/** Opciones del filtro «tipo de evento» de la trayectoria (valores de `kind`: a confirmar). */
export const TRAJECTORY_KIND_LABELS: Record<string, string> = {
  RECEIPT: "Recepciones",
  MOVEMENT: "Movimientos",
  RESERVATION: "Reservas",
  PICKING: "Preparación",
  DISPATCH: "Despachos",
  DELIVERY: "Entregas",
  INCIDENT: "Incidencias",
}

const KIND_ICONS: [string, LucideIcon][] = [
  ["incident", TriangleAlert],
  ["discrepanc", TriangleAlert],
  ["deliver", MapPinCheck],
  ["return", Undo2],
  ["dispatch", Truck],
  ["shipment", PackageSearch],
  ["tracking", PackageSearch],
  ["package", PackageSearch],
  ["pick", PackageOpen],
  ["reserv", BookmarkCheck],
  ["movement", ArrowRightLeft],
  ["transfer", ArrowRightLeft],
  ["receipt", PackageCheck],
  ["approval", BadgeCheck],
  ["request", ClipboardList],
  ["order", ClipboardList],
]

/** Ícono del evento según su `kind` (coincidencia por fragmento; genérico si no se reconoce). */
export function kindIcon(kind: string): LucideIcon {
  const lower = kind.toLowerCase()
  return KIND_ICONS.find(([fragment]) => lower.includes(fragment))?.[1] ?? Circle
}

/** Acceso de trazabilidad de un resultado: trayectoria o línea de tiempo, o el detalle. */
export function traceTarget(result: TraceSearchResult, isExternal: boolean): string | null {
  switch (result.type.toUpperCase()) {
    case "PRODUCT":
      return trajectoryPath("product", result.id)
    case "LOT":
      return trajectoryPath("lot", result.id)
    case "SERIAL":
      return trajectoryPath("serial", result.id)
    case "ORDER":
      return timelinePath("order", result.id)
    case "RECEIPT":
      return timelinePath("receipt", result.id)
    case "SHIPMENT":
      return timelinePath("shipment", result.id)
    default:
      return refPath(result.type, result.id, { isExternal })
  }
}
