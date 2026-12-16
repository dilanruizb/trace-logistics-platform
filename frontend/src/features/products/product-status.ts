import type { ConfirmRequest } from "@/components/confirm-dialog"
import type { Product } from "@/types/products"

/** Confirmación para desactivar o reactivar un producto. */
export function productStatusRequest(
  product: Product,
  setActive: (input: { id: string; active: boolean }) => Promise<unknown>
): ConfirmRequest {
  const activate = !product.is_active
  return {
    title: activate ? `¿Reactivar ${product.sku}?` : `¿Desactivar ${product.sku}?`,
    description: activate
      ? "El producto volverá a estar disponible para nuevas operaciones."
      : "El producto no admitirá nuevos identificadores, lotes ni series. Su historial se conserva.",
    confirmLabel: activate ? "Reactivar" : "Desactivar",
    destructive: !activate,
    onConfirm: () => setActive({ id: product.id, active: activate }),
  }
}
