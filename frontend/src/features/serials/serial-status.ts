import type { ConfirmRequest } from "@/components/confirm-dialog"
import { SERIAL_STATUS_LABELS } from "@/lib/catalog-labels"
import type { Serial, SerialStatus } from "@/types/serials"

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

export function serialStatusRequest(
  serial: Serial,
  status: SerialStatus,
  save: (input: { id: string; body: { status: SerialStatus } }) => Promise<unknown>
): ConfirmRequest {
  return {
    title: `¿${SERIAL_STATUS_ACTIONS[status]} el número de serie ${serial.serial_number}?`,
    description: `${DESCRIPTIONS[status]} Estado actual: ${SERIAL_STATUS_LABELS[serial.status]}.`,
    confirmLabel: SERIAL_STATUS_ACTIONS[status],
    destructive: status !== "ACTIVE",
    onConfirm: () => save({ id: serial.id, body: { status } }),
  }
}
