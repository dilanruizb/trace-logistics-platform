import { formatQuantity } from "@/lib/quantity"
import { isApiError, type ApiError } from "@/services/api-client"

/** Mensajes propios de códigos de negocio de la API (sin depender del texto del backend). */
export const API_ERROR_MESSAGES: Readonly<Record<string, string>> = {
  location_inbound_blocked:
    "La ubicación está bloqueada para entrada: no admite ingresos de mercadería. Elegí otra ubicación o pedí que la desbloqueen.",
  location_outbound_blocked:
    "La ubicación está bloqueada para salida: su existencia no se puede reservar, egresar ni despachar en transferencias.",
  stock_held_by_discrepancy:
    "La cantidad está retenida por una discrepancia abierta: solo se libera o egresa resolviendo la discrepancia.",
  lot_not_active:
    "El lote no está activo (bloqueado, en cuarentena o inactivo) y no admite recepciones. Reactivalo o usá otro lote.",
  serial_not_active:
    "El número de serie no está activo y no admite recepciones. Reactivalo o revisá la serie.",
  internal_user_required:
    "Esta acción solo la pueden realizar usuarios internos del operador logístico.",
  idempotency_key_conflict:
    "Este envío ya se había registrado con otros datos. Revisá las recepciones de la orden antes de volver a intentar.",
  idempotency_key_required:
    "No se pudo identificar el envío para evitar duplicados. Volvé a intentar.",
  invalid_idempotency_key:
    "No se pudo identificar el envío para evitar duplicados. Volvé a intentar.",
  insufficient_stock: "No hay existencia disponible suficiente.",
}

function quantityDetail(value: unknown): string | null {
  if (typeof value === "number" && Number.isFinite(value)) return String(value)
  if (typeof value === "string" && value.trim() !== "" && Number.isFinite(Number(value))) {
    return value
  }
  return null
}

function insufficientStockMessage(error: ApiError): string {
  const parts = [API_ERROR_MESSAGES.insufficient_stock]
  const available = quantityDetail(error.details.available)
  const requested = quantityDetail(error.details.requested)
  if (available !== null && requested !== null) {
    parts.push(
      `Disponible: ${formatQuantity(available)} · Solicitado: ${formatQuantity(requested)}.`
    )
  }
  const blocked = error.details.outbound_blocked
  const blockedQuantity = quantityDetail(blocked)
  if (blockedQuantity !== null) {
    if (Number(blockedQuantity) > 0) {
      parts.push(
        `${formatQuantity(blockedQuantity)} están en ubicaciones bloqueadas para salida y no se pueden usar.`
      )
    }
  } else if (blocked === true) {
    parts.push(
      "Parte de la existencia está en ubicaciones bloqueadas para salida y no se puede usar."
    )
  }
  return parts.join(" ")
}

function heldMessage(error: ApiError): string {
  const parts = [API_ERROR_MESSAGES.stock_held_by_discrepancy]
  const held = quantityDetail(error.details.held)
  const operable = quantityDetail(error.details.operable)
  if (held !== null && operable !== null) {
    parts.push(`Retenido: ${formatQuantity(held)} · Operable: ${formatQuantity(operable)}.`)
  }
  return parts.join(" ")
}

/**
 * Mensaje propio para un código de negocio conocido (con los datos de `details` cuando aportan),
 * o `null` si el código no tiene un mensaje propio.
 */
export function knownApiErrorMessage(error: unknown): string | null {
  if (!isApiError(error)) return null
  if (error.code === "insufficient_stock") return insufficientStockMessage(error)
  if (error.code === "stock_held_by_discrepancy") return heldMessage(error)
  return API_ERROR_MESSAGES[error.code] ?? null
}

/** Mensaje comprensible para mostrar un error de la API en un estado de error. */
export function describeApiError(error: unknown): string {
  if (isApiError(error)) {
    if (error.code === "network_error") {
      return "No se pudo establecer conexión con el servidor de TRACE. Verificá tu conexión e intentá nuevamente."
    }
    const known = knownApiErrorMessage(error)
    if (known) return known
    if (error.status === 403) {
      return "No tenés permisos para ver esta información."
    }
    if (error.code === "http_error" || error.code === "invalid_response") return error.message
    return `${error.message} (código: ${error.code})`
  }
  return "Ocurrió un error inesperado al consultar el servidor."
}
