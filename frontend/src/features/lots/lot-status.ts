import type { ConfirmRequest } from "@/components/confirm-dialog"
import { LOT_STATUS_LABELS } from "@/lib/catalog-labels"
import type { Lot, LotStatus } from "@/types/lots"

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

export function lotStatusRequest(
  lot: Lot,
  status: LotStatus,
  save: (input: { id: string; body: { status: LotStatus } }) => Promise<unknown>
): ConfirmRequest {
  return {
    title: `¿${LOT_STATUS_ACTIONS[status]} el lote ${lot.lot_code}?`,
    description: `${DESCRIPTIONS[status]} Estado actual: ${LOT_STATUS_LABELS[lot.status]}.`,
    confirmLabel: LOT_STATUS_ACTIONS[status],
    destructive: status === "BLOCKED" || status === "INACTIVE",
    onConfirm: () => save({ id: lot.id, body: { status } }),
  }
}
