import { formatQuantity, isPositive } from "@/lib/quantity"
import type { ProductAvailability } from "@/types/orders"
import type { Approval, Destination, OperationRequest } from "@/types/requests"

/** Dirección legible de un destino (`null` si no hay datos). */
export function destinationAddress(destination: Destination | null): string | null {
  if (!destination) return null
  const parts = [
    destination.address,
    [destination.postal_code, destination.city].filter(Boolean).join(" "),
    destination.province,
    destination.country_code,
  ].filter((part) => part && part.trim() !== "")
  return parts.length > 0 ? parts.join(", ") : null
}

/** Contacto legible de un destino (teléfono y email). */
export function destinationContact(destination: Destination | null): string | null {
  if (!destination) return null
  const parts = [destination.phone, destination.email].filter((part) => part && part !== "")
  return parts.length > 0 ? parts.join(" · ") : null
}

/** Aprobaciones de la versión vigente que cuentan para completar las requeridas. */
export function countingApprovals(request: Pick<OperationRequest, "approvals">): Approval[] {
  return request.approvals.filter((approval) => approval.counts && approval.decision !== "REJECTED")
}

/**
 * Texto de lo excluido del disponible (ubicaciones bloqueadas, vencidos, lotes no activos y lo
 * que ya está en ubicaciones de despacho).
 */
export function excludedSummary(item: ProductAvailability): string | null {
  const parts: string[] = []
  if (isPositive(item.excluded_outbound_blocked)) {
    parts.push(
      `${formatQuantity(item.excluded_outbound_blocked)} en ubicaciones bloqueadas para salida`
    )
  }
  if (isPositive(item.excluded_expired)) {
    parts.push(`${formatQuantity(item.excluded_expired)} vencido`)
  }
  if (isPositive(item.excluded_not_active_lot)) {
    parts.push(`${formatQuantity(item.excluded_not_active_lot)} de lotes no activos`)
  }
  if (isPositive(item.excluded_dispatch_staging)) {
    parts.push(`${formatQuantity(item.excluded_dispatch_staging)} en ubicaciones de despacho`)
  }
  return parts.length > 0 ? `No disponible: ${parts.join(" · ")}.` : null
}
