import type { StatusChangeRequest } from "@/components/reason-dialog"
import { STATUS_REASON_MAX, STATUS_REASON_MIN } from "@/features/lots/lot-status"
import { SERIAL_STATUS_LABELS } from "@/lib/catalog-labels"
import { SERIAL_STATUSES, type Serial, type SerialStatus, type SerialUpdate } from "@/types/serials"

export const SERIAL_STATUS_ACTIONS: Record<SerialStatus, string> = {
  ACTIVE: "Activar",
  BLOCKED: "Bloquear",
  INACTIVE: "Desactivar",
}

const DESCRIPTIONS: Record<SerialStatus, string> = {
  ACTIVE: "El número de serie volverá a estar disponible para operar.",
  BLOCKED: "El número de serie quedará bloqueado y no podrá usarse en nuevas operaciones.",
  INACTIVE: "El número de serie quedará inactivo. No se borra: se conserva su historial.",
}

/** Pasar de `BLOCKED` a `ACTIVE` es una reactivación (permiso `lots.release`). */
export function isSerialReactivation(from: SerialStatus, to: SerialStatus): boolean {
  return from === "BLOCKED" && to === "ACTIVE"
}

/** Salir de `BLOCKED` (a activo o inactivo) exige `lots.release` y motivo. */
export function isSerialHoldRelease(from: SerialStatus, to: SerialStatus): boolean {
  return from === "BLOCKED" && to !== "BLOCKED"
}

/** Estados a los que se ofrece llevar una serie; sin `lots.release` no se ofrece reactivarla. */
export function serialStatusTargets(from: SerialStatus, canRelease: boolean): SerialStatus[] {
  return SERIAL_STATUSES.filter(
    (status) => status !== from && (canRelease || !isSerialHoldRelease(from, status))
  )
}

type SaveSerial = (input: { id: string; body: SerialUpdate }) => Promise<unknown>

/** Confirmación del cambio de estado; la reactivación pide motivo obligatorio. */
export function serialStatusRequest(
  serial: Serial,
  status: SerialStatus,
  save: SaveSerial
): StatusChangeRequest {
  const current = `Estado actual: ${SERIAL_STATUS_LABELS[serial.status]}.`
  if (isSerialHoldRelease(serial.status, status)) {
    const reactivation = isSerialReactivation(serial.status, status)
    return {
      kind: "reason",
      request: {
        title: reactivation
          ? `¿Reactivar el número de serie ${serial.serial_number}?`
          : `¿Liberar y desactivar el número de serie ${serial.serial_number}?`,
        description: `${DESCRIPTIONS[status]} ${current} El cambio queda registrado en la auditoría con su motivo.`,
        confirmLabel: reactivation ? "Reactivar" : "Desactivar",
        label: reactivation ? "Motivo de la reactivación" : "Motivo de la liberación",
        minLength: STATUS_REASON_MIN,
        maxLength: STATUS_REASON_MAX,
        fieldName: "status_reason",
        onConfirm: (reason) =>
          save({ id: serial.id, body: { status, status_reason: reason ?? "" } }),
      },
    }
  }
  return {
    kind: "confirm",
    request: {
      title: `¿${SERIAL_STATUS_ACTIONS[status]} el número de serie ${serial.serial_number}?`,
      description: `${DESCRIPTIONS[status]} ${current}`,
      confirmLabel: SERIAL_STATUS_ACTIONS[status],
      destructive: status !== "ACTIVE",
      onConfirm: () => save({ id: serial.id, body: { status } }),
    },
  }
}
