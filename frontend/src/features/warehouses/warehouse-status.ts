import type { ConfirmRequest } from "@/components/confirm-dialog"
import type { Warehouse } from "@/types/warehouses"

/** Confirmación para desactivar o reactivar un depósito. */
export function warehouseStatusRequest(
  warehouse: Warehouse,
  setActive: (input: { id: string; active: boolean }) => Promise<unknown>
): ConfirmRequest {
  const activate = !warehouse.is_active
  return {
    title: activate ? `¿Reactivar ${warehouse.code}?` : `¿Desactivar ${warehouse.code}?`,
    description: activate
      ? "El depósito volverá a admitir recepciones y movimientos."
      : "El depósito no admitirá nuevas operaciones. No se puede desactivar si tiene existencia física.",
    confirmLabel: activate ? "Reactivar" : "Desactivar",
    destructive: !activate,
    onConfirm: () => setActive({ id: warehouse.id, active: activate }),
  }
}
