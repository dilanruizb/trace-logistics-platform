import type { ReceiptOrder } from "@/types/receipts"

/** Admite registrar recepciones (y cerrarse): abierta o recibida parcialmente. */
export function isReceivable(order: Pick<ReceiptOrder, "status">): boolean {
  return order.status === "OPEN" || order.status === "PARTIALLY_RECEIVED"
}
