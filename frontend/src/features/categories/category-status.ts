import type { ConfirmRequest } from "@/components/confirm-dialog"
import type { Category } from "@/types/categories"

/** Confirmación para desactivar o reactivar una categoría. */
export function categoryStatusRequest(
  category: Category,
  setActive: (input: { id: string; active: boolean }) => Promise<unknown>
): ConfirmRequest {
  const activate = !category.is_active
  return {
    title: activate
      ? `¿Reactivar la categoría ${category.name}?`
      : `¿Desactivar la categoría ${category.name}?`,
    description: activate
      ? "La categoría volverá a estar disponible para clasificar productos. Su categoría padre debe estar activa."
      : "La categoría no podrá asignarse a nuevos productos. Primero tenés que desactivar sus subcategorías activas.",
    confirmLabel: activate ? "Reactivar" : "Desactivar",
    destructive: !activate,
    onConfirm: () => setActive({ id: category.id, active: activate }),
  }
}
