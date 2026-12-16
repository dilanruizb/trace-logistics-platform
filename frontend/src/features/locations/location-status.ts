import type { ConfirmRequest } from "@/components/confirm-dialog"
import type { Location, LocationBlockDirection } from "@/types/locations"

/** Confirmación para desactivar o reactivar una ubicación. */
export function locationStatusRequest(
  location: Location,
  setActive: (input: { id: string; active: boolean }) => Promise<unknown>
): ConfirmRequest {
  const activate = !location.is_active
  return {
    title: activate ? `¿Reactivar ${location.full_code}?` : `¿Desactivar ${location.full_code}?`,
    description: activate
      ? "La ubicación volverá a estar disponible para nuevas operaciones."
      : "No se puede desactivar si tiene existencia o ubicaciones hijas activas.",
    confirmLabel: activate ? "Reactivar" : "Desactivar",
    destructive: !activate,
    onConfirm: () => setActive({ id: location.id, active: activate }),
  }
}

const DIRECTION_TEXT: Record<LocationBlockDirection, { noun: string; effects: string }> = {
  inbound: {
    noun: "entrada",
    effects:
      "No admitirá ingresos de mercadería (recepciones, reubicaciones, ajustes positivos ni transferencias hacia ella).",
  },
  outbound: {
    noun: "salida",
    effects:
      "Su existencia no se usará para reservas, egresos ni despachos de transferencias. Las reubicaciones internas, resoluciones de discrepancias y reversiones siguen permitidas.",
  },
}

/** Indica si la ubicación está bloqueada en el sentido indicado. */
export function isBlockedFor(location: Location, direction: LocationBlockDirection): boolean {
  return direction === "inbound" ? location.inbound_blocked : location.outbound_blocked
}

/** Texto de la acción del menú para bloquear o desbloquear en un sentido. */
export function locationBlockActionLabel(
  location: Location,
  direction: LocationBlockDirection
): string {
  const noun = DIRECTION_TEXT[direction].noun
  return isBlockedFor(location, direction) ? `Desbloquear ${noun}` : `Bloquear ${noun}`
}

/** Confirmación para bloquear o desbloquear una ubicación en un sentido (entrada o salida). */
export function locationBlockRequest(
  location: Location,
  direction: LocationBlockDirection,
  setBlocked: (input: {
    id: string
    direction: LocationBlockDirection
    blocked: boolean
  }) => Promise<unknown>
): ConfirmRequest {
  const block = !isBlockedFor(location, direction)
  const { noun, effects } = DIRECTION_TEXT[direction]
  return {
    title: block
      ? `¿Bloquear ${location.full_code} para ${noun}?`
      : `¿Desbloquear ${location.full_code} para ${noun}?`,
    description: block
      ? `${effects} La existencia actual se conserva.`
      : direction === "inbound"
        ? "La ubicación volverá a admitir el ingreso de mercadería."
        : "La existencia de la ubicación volverá a estar disponible para reservas y salidas.",
    confirmLabel: block ? `Bloquear ${noun}` : `Desbloquear ${noun}`,
    destructive: block,
    onConfirm: () => setBlocked({ id: location.id, direction, blocked: block }),
  }
}
