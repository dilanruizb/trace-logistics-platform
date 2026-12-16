import {
  ArrowRightLeft,
  MinusCircle,
  MoreHorizontal,
  ShieldAlert,
  SlidersHorizontal,
} from "lucide-react"

import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import type { OperationKind } from "@/features/inventory/operation-schema"
import type { InventoryBalance } from "@/types/inventory"

const ITEMS: Record<OperationKind, { label: string; icon: typeof ArrowRightLeft }> = {
  relocation: { label: "Cambiar de ubicación", icon: ArrowRightLeft },
  status: { label: "Cambiar estado", icon: ShieldAlert },
  issue: { label: "Registrar egreso", icon: MinusCircle },
  adjustment: { label: "Registrar ajuste", icon: SlidersHorizontal },
}

/** Menú de operaciones de un saldo. No se muestra si no hay operaciones posibles. */
export function BalanceActions({
  balance,
  kinds,
  onSelect,
}: {
  balance: InventoryBalance
  kinds: OperationKind[]
  onSelect: (kind: OperationKind, balance: InventoryBalance) => void
}) {
  if (kinds.length === 0) return null
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label={`Operaciones para ${balance.product_sku} en ${balance.location_code}`}
        >
          <MoreHorizontal aria-hidden="true" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        {kinds.map((kind) => {
          const { label, icon: Icon } = ITEMS[kind]
          return (
            <DropdownMenuItem key={kind} onSelect={() => onSelect(kind, balance)}>
              <Icon aria-hidden="true" />
              {label}
            </DropdownMenuItem>
          )
        })}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
