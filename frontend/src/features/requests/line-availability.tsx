import { CircleAlert, LoaderCircle, PackageSearch } from "lucide-react"

import { useAvailability } from "@/features/orders/use-orders"
import { excludedSummary } from "@/features/requests/request-format"
import { formatPlainDate } from "@/lib/catalog-labels"
import { formatQuantity } from "@/lib/quantity"
import { cn } from "@/lib/utils"

interface LineAvailabilityProps {
  customerId: string
  warehouseId: string
  productId: string
  lotId?: string | null
  /** Cantidad pedida (normalizada o tipeada), para avisar si supera lo disponible. */
  quantity?: string
  className?: string
}

/** Disponibilidad en vivo de un producto (y lote) en un depósito, para una línea. */
export function LineAvailability({
  customerId,
  warehouseId,
  productId,
  lotId,
  quantity,
  className,
}: LineAvailabilityProps) {
  const ready = customerId !== "" && warehouseId !== "" && productId !== ""
  const query = useAvailability(
    ready
      ? {
          customer_id: customerId,
          warehouse_id: warehouseId,
          product_ids: [productId],
          lot_id: lotId || null,
        }
      : null
  )

  if (!ready) {
    return (
      <p className={cn("text-xs text-muted-foreground", className)}>
        Elegí el depósito y el producto para ver la disponibilidad.
      </p>
    )
  }
  if (query.isPending) {
    return (
      <p
        role="status"
        className={cn("flex items-center gap-1.5 text-xs text-muted-foreground", className)}
      >
        <LoaderCircle className="size-3.5 animate-spin" aria-hidden="true" />
        Consultando disponibilidad…
      </p>
    )
  }
  if (query.isError) {
    return (
      <p className={cn("flex items-center gap-1.5 text-xs text-destructive", className)}>
        <CircleAlert className="size-3.5" aria-hidden="true" />
        No se pudo consultar la disponibilidad.
      </p>
    )
  }

  const item = query.data.find((entry) => entry.product_id === productId)
  const available = item?.available_quantity ?? "0"
  const excluded = item ? excludedSummary(item) : null
  const requested = quantity && Number.isFinite(Number(quantity)) ? Number(quantity) : null
  const exceeds = requested !== null && requested > Number(available)
  const lot = lotId ? item?.lots.find((entry) => entry.lot_id === lotId) : undefined

  return (
    <div
      className={cn("flex flex-col gap-1 rounded-md bg-muted/50 px-3 py-2 text-xs", className)}
      aria-label="Disponibilidad"
      role="group"
    >
      <p className="flex items-center gap-1.5">
        <PackageSearch className="size-3.5 text-muted-foreground" aria-hidden="true" />
        <span>
          Disponible: <strong className="tabular-nums">{formatQuantity(available)}</strong>
          {lot?.expires_on && (
            <span className="text-muted-foreground">
              {" "}
              · vence {formatPlainDate(lot.expires_on)}
            </span>
          )}
        </span>
      </p>
      {excluded && <p className="text-muted-foreground">{excluded}</p>}
      {exceeds && (
        <p className="text-amber-700 dark:text-amber-300">
          Supera lo disponible: al aprobarse se reservará lo que haya y el resto quedará pendiente.
        </p>
      )}
    </div>
  )
}
