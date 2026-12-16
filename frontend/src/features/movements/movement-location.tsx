import { ArrowRight } from "lucide-react"

import { STOCK_STATUS_LABELS } from "@/lib/inventory-labels"
import type { InventoryMovement } from "@/types/inventory"

/** "A/01 (Disponible) → B/02 (Bloqueada)". */
export function MovementRoute({ movement }: { movement: InventoryMovement }) {
  const from = movement.from_location_code
    ? `${movement.from_location_code}${movement.from_status ? ` (${STOCK_STATUS_LABELS[movement.from_status]})` : ""}`
    : null
  const to = movement.to_location_code
    ? `${movement.to_location_code}${movement.to_status ? ` (${STOCK_STATUS_LABELS[movement.to_status]})` : ""}`
    : null
  return (
    <span className="inline-flex flex-wrap items-center gap-1 font-mono text-xs">
      <span>{from ?? "—"}</span>
      <ArrowRight className="size-3 text-muted-foreground" aria-label="hacia" />
      <span>{to ?? "—"}</span>
    </span>
  )
}
