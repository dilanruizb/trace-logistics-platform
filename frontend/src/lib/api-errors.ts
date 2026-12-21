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
  request_not_editable:
    "La solicitud ya no se puede editar: solo se modifican las solicitudes en borrador. Si está pendiente, retirala para volver a editarla.",
  request_not_pending:
    "La solicitud ya no está pendiente de aprobación (otra persona la decidió, la retiraron o la cancelaron). Actualizá la pantalla.",
  approval_already_recorded:
    "Ya registraste tu decisión sobre esta versión de la solicitud. Falta la decisión de otro aprobador.",
  self_approval_not_allowed:
    "Sos quien hizo la solicitud y la política de aprobación no permite autoaprobarla: la tiene que decidir otra persona.",
  approval_policy_already_exists:
    "Ya existe una política activa para ese cliente y tipo de solicitud. Editala o desactivala antes de crear otra.",
  order_has_open_picking:
    "El pedido tiene órdenes de preparación abiertas. Completalas o cancelalas antes de cancelar el pedido.",
  nothing_to_pick:
    "No hay nada reservado pendiente de preparar en este pedido (o ya está incluido en otra preparación abierta).",
  picking_assigned_to_other:
    "La preparación está asignada a otro operador. Pedile a un supervisor que la reasigne.",
  picking_mismatch:
    "El lote, la serie o la ubicación no coinciden con los indicados para esta línea. Verificá la mercadería antes de confirmar.",
  picking_line_already_confirmed:
    "La línea ya fue confirmada. Actualizá la pantalla para ver su estado.",
  picking_not_in_progress:
    "La preparación no está en curso: iniciala antes de confirmar líneas (o ya fue completada o cancelada).",
  picking_lines_pending:
    "Todavía hay líneas sin confirmar. Confirmá todas las líneas antes de completar la preparación.",
  picking_not_cancellable: "La preparación ya está completada y no se puede cancelar.",
  invalid_staging_location:
    "La ubicación de despacho no es válida: tiene que ser una ubicación de despacho activa del depósito del pedido.",
  invalid_assignee:
    "El usuario no existe, está inactivo o no puede preparar pedidos de este cliente. Elegí otro operador.",
  picking_not_open:
    "La preparación ya está cerrada (completada o cancelada). Actualizá la pantalla para ver su estado.",
  picking_not_pending:
    "La preparación ya no está pendiente: solo se inicia una preparación pendiente. Actualizá la pantalla.",
  reservation_changed:
    "La reserva de esta línea cambió (se liberó, se consumió o se modificó). Recargamos la preparación: revisá su estado y, si la línea ya no se puede confirmar, cancelá la preparación y generala de nuevo.",
  difference_already_reviewed:
    "Otra persona ya revisó esta diferencia. Actualizá la pantalla para ver su estado.",
  picking_line_already_open:
    "Parte de esa existencia reservada ya está incluida en otra preparación abierta. Actualizá el pedido antes de volver a intentar.",
  order_cancelled: "El pedido está cancelado y no admite esta operación.",
  nothing_to_close: "No hay cantidades pendientes sin reservar para cerrar como faltante.",
  request_not_draft:
    "La solicitud ya no está en borrador: solo se envían solicitudes en borrador. Actualizá la pantalla.",
  request_not_cancellable:
    "La solicitud ya no se puede cancelar: solo se cancelan solicitudes en borrador o enviadas. Si ya fue aprobada, cancelala desde su pedido u orden de recepción.",
  request_already_converted:
    "La solicitud ya fue convertida en un pedido u orden de recepción. Actualizá la pantalla.",
  approved_exceeds_requested: "La cantidad aprobada no puede superar la cantidad pedida.",
  nothing_approved:
    "Todas las cantidades aprobadas son cero: aprobá al menos una cantidad mayor que 0, o rechazá la solicitud.",
  reservation_managed_by_order:
    "La reserva pertenece a un pedido: se libera o se consume desde el pedido (cancelándolo, cerrando faltantes o preparándolo), no desde la reserva.",
  invalid_shipment_transition:
    "El envío no puede pasar a ese estado desde su estado actual. Actualizá la pantalla para ver su situación.",
  order_not_ready_for_dispatch:
    "El pedido todavía no está listo para despacho: terminá de preparar la mercadería antes de crear el envío.",
  carrier_inactive: "El transportista está inactivo. Activalo o elegí otro transportista.",
  carrier_service_inactive: "El servicio del transportista está inactivo. Elegí otro servicio.",
  carrier_has_active_shipments:
    "El transportista tiene envíos despachados, en tránsito o en reparto: no se puede desactivar hasta que terminen.",
  carrier_code_already_exists: "Ya existe un transportista con ese código.",
  carrier_service_code_already_exists: "Ya existe un servicio con ese código en el transportista.",
  destination_not_covered:
    "El destino queda fuera de la cobertura del transportista (o del servicio elegido). Elegí otro transportista o servicio.",
  shipment_not_editable:
    "El envío ya no se puede editar: solo se modifican sus paquetes y su destino mientras está pendiente de despacho.",
  quantity_exceeds_packable:
    "La cantidad supera lo que se puede empacar de esa línea del pedido (preparado, menos lo ya enviado o empacado en otros envíos).",
  stock_not_at_dispatch:
    "El lote o la serie no está en la ubicación de despacho reservado para esa línea del pedido.",
  service_weight_exceeded: "El peso del paquete supera el máximo del servicio del transportista.",
  service_packages_exceeded:
    "La cantidad de paquetes supera el máximo del servicio del transportista.",
  shipment_not_dispatchable:
    "Un envío no se puede agregar al despacho: tiene que estar preparado, ser del mismo depósito y transportista, y no estar en otro despacho abierto.",
  order_has_shipments:
    "El pedido tiene envíos despachados y no se puede cancelar. Gestioná la devolución desde sus envíos.",
  order_has_open_shipments:
    "El pedido tiene envíos pendientes o preparados. Cancelalos antes de cancelar el pedido.",
  role_name_exists: "Ya existe un rol con ese nombre. Elegí otro nombre.",
  system_role_locked: "Este rol de sistema está protegido y sus permisos no se pueden modificar.",
  privilege_escalation:
    "No podés otorgar permisos que vos no tenés. Quitá los permisos que excedan los tuyos e intentá de nuevo.",
  role_not_allowed_for_carrier_user:
    "A un usuario de transportista solo se le puede asignar el rol Transportista.",
  shipment_not_deliverable:
    "El envío no está en reparto: solo se registra una entrega mientras está En reparto (o se reprograma una entrega fallida). Actualizá la pantalla.",
  delivery_exceeds_pending:
    "La cantidad entregada supera lo que todavía está pendiente de entrega. Revisá las cantidades.",
  evidence_required:
    "Una entrega completa o parcial necesita al menos una evidencia válida (firma o foto). Una evidencia válida no se puede anular si es la última.",
  max_delivery_attempts_reached:
    "Se alcanzó el máximo de intentos de entrega: ya no se puede reprogramar, solo devolver el envío.",
  evidence_already_voided: "La evidencia ya fue anulada.",
  nothing_pending: "El envío no tiene cantidades pendientes de entrega.",
  nothing_to_return: "No hay cantidades pendientes para devolver: el envío ya fue entregado.",
  idempotency_conflict:
    "Esta entrega ya se había registrado con otros datos o para otro envío. Actualizá la pantalla antes de volver a intentar.",
  invalid_incident_transition:
    "La incidencia no puede pasar a ese estado desde su estado actual. Actualizá la pantalla para ver su situación.",
  assignee_required:
    "Para pasar a resolución la incidencia necesita un responsable asignado. Asignala primero.",
  incident_not_editable:
    "La incidencia ya no admite este cambio en su estado actual (por ejemplo, una incidencia cerrada o resuelta no se puede asignar ni modificar).",
  closure_requires_different_user:
    "Este tipo de incidencia exige que el cierre lo haga otra persona distinta de quien la resolvió, con permiso de aprobar cierres.",
  incident_type_inactive:
    "El tipo de incidencia está inactivo y no se puede usar para nuevas incidencias. Elegí otro tipo.",
  invalid_related_reference:
    "La operación relacionada no existe, no es del mismo cliente o no está dentro de tu alcance. Revisá la referencia.",
  assignee_not_eligible:
    "El responsable elegido no puede gestionar incidencias de este cliente (tiene que ser un usuario interno activo con permiso de gestión).",
  future_date_not_allowed: "La fecha de la incidencia no puede ser futura.",
  incident_type_code_already_exists: "Ya existe un tipo de incidencia con ese código.",
  incident_type_in_use:
    "El tipo es del sistema y tiene incidencias abiertas: no se puede desactivar hasta que se cierren.",
  invalid_signature: "La firma de la integración no es válida.",
  concurrency_conflict:
    "Otra operación modificó estos datos al mismo tiempo. Actualizá la pantalla y volvé a intentar.",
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
