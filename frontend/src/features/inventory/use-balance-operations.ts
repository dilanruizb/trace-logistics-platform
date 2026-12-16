import { useAuth } from "@/features/auth/auth-context"
import { useCustomerScope } from "@/features/customers/use-customers"
import { STATUS_TRANSITIONS, type OperationKind } from "@/features/inventory/operation-schema"
import { isPositive } from "@/lib/quantity"
import type { InventoryBalance } from "@/types/inventory"

/** Operaciones permitidas sobre un saldo para el usuario actual (ayuda visual). */
export function useBalanceOperations() {
  const { hasPermission } = useAuth()
  const scope = useCustomerScope()
  const canMove = !scope.isExternal && hasPermission("inventory.move")
  const canAdjust = !scope.isExternal && hasPermission("inventory.adjust")
  return {
    any: canMove || canAdjust,
    available(balance: InventoryBalance): OperationKind[] {
      if (balance.stock_status === "IN_TRANSIT") return []
      const kinds: OperationKind[] = []
      const movable =
        balance.stock_status === "AVAILABLE"
          ? isPositive(balance.available_quantity)
          : isPositive(balance.quantity)
      if (canMove && movable) {
        kinds.push("relocation")
        if (STATUS_TRANSITIONS[balance.stock_status].length > 0) kinds.push("status")
        kinds.push("issue")
      }
      if (canAdjust) kinds.push("adjustment")
      return kinds
    },
  }
}
