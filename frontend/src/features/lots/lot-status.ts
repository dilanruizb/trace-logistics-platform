import type { StatusChangeRequest } from "@/components/reason-dialog"
import { LOT_STATUS_LABELS } from "@/lib/catalog-labels"
import { LOT_STATUSES, type Lot, type LotStatus, type LotUpdate } from "@/types/lots"

/** Acción del menú para llevar un lote a cada estado. */
export const LOT_STATUS_ACTIONS: Record<LotStatus, string> = {
  ACTIVE: "Activar",
  QUARANTINE: "Poner en cuarentena",
  BLOCKED: "Bloquear",
  INACTIVE: "Desactivar",
}

const DESCRIPTIONS: Record<LotStatus, string> = {
  ACTIVE: "El lote volverá a estar disponible para operar.",
  QUARANTINE: "El lote quedará en cuarentena hasta que se resuelva su inspección.",
  BLOCKED: "El lote quedará bloqueado y no podrá usarse en nuevas operaciones.",
  INACTIVE: "El lote quedará inactivo. No se borra: se conserva su historial.",
}

/** Largo del motivo de una reactivación (`status_reason`). */
export const STATUS_REASON_MIN = 5
export const STATUS_REASON_MAX = 500

/** Pasar de `BLOCKED` o `QUARANTINE` a `ACTIVE` es una reactivación (permiso `lots.release`). */
export function isLotReactivation(from: LotStatus, to: LotStatus): boolean {
  return to === "ACTIVE" && (from === "BLOCKED" || from === "QUARANTINE")
}

const LOT_HOLDS: LotStatus[] = ["BLOCKED", "QUARANTINE"]

/**
 * Salir de `BLOCKED`/`QUARANTINE` hacia un estado que no es de retención (activo o inactivo) exige
 * `lots.release` y motivo: así no se evita la reactivación pasando antes por inactivo.
 */
export function isLotHoldRelease(from: LotStatus, to: LotStatus): boolean {
  return LOT_HOLDS.includes(from) && !LOT_HOLDS.includes(to)
}

/**
 * Estados a los que se ofrece llevar un lote desde `from`. Sin `lots.release` no se ofrece la
 * reactivación (el backend responde 403 igualmente).
 */
export function lotStatusTargets(from: LotStatus, canRelease: boolean): LotStatus[] {
  return LOT_STATUSES.filter(
    (status) => status !== from && (canRelease || !isLotHoldRelease(from, status))
  )
}

type SaveLot = (input: { id: string; body: LotUpdate }) => Promise<unknown>

/** Confirmación del cambio de estado; la reactivación pide motivo obligatorio. */
export function lotStatusRequest(lot: Lot, status: LotStatus, save: SaveLot): StatusChangeRequest {
  const current = `Estado actual: ${LOT_STATUS_LABELS[lot.status]}.`
  if (isLotHoldRelease(lot.status, status)) {
    const reactivation = isLotReactivation(lot.status, status)
    return {
      kind: "reason",
      request: {
        title: reactivation
          ? `¿Reactivar el lote ${lot.lot_code}?`
          : `¿Liberar y desactivar el lote ${lot.lot_code}?`,
        description: `${DESCRIPTIONS[status]} ${current} El cambio queda registrado en la auditoría con su motivo.`,
        confirmLabel: reactivation ? "Reactivar" : "Desactivar",
        label: reactivation ? "Motivo de la reactivación" : "Motivo de la liberación",
        minLength: STATUS_REASON_MIN,
        maxLength: STATUS_REASON_MAX,
        fieldName: "status_reason",
        onConfirm: (reason) => save({ id: lot.id, body: { status, status_reason: reason ?? "" } }),
      },
    }
  }
  return {
    kind: "confirm",
    request: {
      title: `¿${LOT_STATUS_ACTIONS[status]} el lote ${lot.lot_code}?`,
      description: `${DESCRIPTIONS[status]} ${current}`,
      confirmLabel: LOT_STATUS_ACTIONS[status],
      destructive: status === "BLOCKED" || status === "INACTIVE",
      onConfirm: () => save({ id: lot.id, body: { status } }),
    },
  }
}
