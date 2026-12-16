import type { Order, OrderLine } from "@/types/orders"

/** Pendiente aún sin reservar de una línea: pendiente − reservado (nunca negativo). */
export function unreservedQuantity(
  line: Pick<OrderLine, "pending_quantity" | "reserved_quantity">
) {
  const value = Number(line.pending_quantity) - Number(line.reserved_quantity)
  return value > 0 ? Number(value.toFixed(3)) : 0
}

/** Hay algo pendiente sin reservar (se puede reasignar stock o cerrar como faltante). */
export function hasUnreserved(order: Pick<Order, "lines">): boolean {
  return order.lines.some((line) => unreservedQuantity(line) > 0)
}

/** Hay algo reservado aún sin preparar (se puede crear una orden de preparación). */
export function hasReservedToPick(order: Pick<Order, "lines">): boolean {
  return order.lines.some((line) => Number(line.reserved_quantity) > 0)
}

/** Preparaciones del pedido que siguen abiertas. */
export function openPickings(order: Pick<Order, "picking_orders">) {
  return order.picking_orders.filter(
    (picking) => picking.status === "PENDING" || picking.status === "IN_PROGRESS"
  )
}
