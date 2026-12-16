import type { ConfirmRequest } from "@/components/confirm-dialog"
import type { Customer } from "@/types/customers"

/** Confirmación para desactivar o reactivar un cliente. */
export function customerStatusRequest(
  customer: Customer,
  setActive: (input: { id: string; active: boolean }) => Promise<unknown>
): ConfirmRequest {
  const activate = !customer.is_active
  return {
    title: activate
      ? `¿Reactivar a ${customer.business_name}?`
      : `¿Desactivar a ${customer.business_name}?`,
    description: activate
      ? "El cliente volverá a estar disponible para nuevas operaciones."
      : "El cliente no podrá usarse en nuevas operaciones. Sus datos e historial se conservan y podés reactivarlo cuando quieras.",
    confirmLabel: activate ? "Reactivar" : "Desactivar",
    destructive: !activate,
    onConfirm: () => setActive({ id: customer.id, active: activate }),
  }
}
