import { CircleCheck } from "lucide-react"
import { Link } from "react-router"

import { TableSkeletonRows } from "@/components/data-states"
import { DiscrepancyStatusBadge, DiscrepancyTypeBadge } from "@/components/inventory-badges"
import { Button } from "@/components/ui/button"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { DISCREPANCY_RESOLUTION_LABELS } from "@/lib/inventory-labels"
import { formatDateTime } from "@/lib/format"
import { formatQuantity } from "@/lib/quantity"
import { cn } from "@/lib/utils"
import type { Discrepancy } from "@/types/discrepancies"

interface DiscrepanciesTableProps {
  items: Discrepancy[]
  isPending?: boolean
  isPlaceholderData?: boolean
  /** Muestra la orden de recepción (en el listado general). */
  showOrder?: boolean
  showCustomer?: boolean
  /** Si se indica, ofrece "Resolver" en las abiertas. */
  onResolve?: (discrepancy: Discrepancy) => void
}

/** Tabla de discrepancias de recepción. */
export function DiscrepanciesTable({
  items,
  isPending = false,
  isPlaceholderData = false,
  showOrder = false,
  showCustomer = false,
  onResolve,
}: DiscrepanciesTableProps) {
  const columns = 5 + (showOrder ? 1 : 0) + (showCustomer ? 1 : 0) + (onResolve ? 1 : 0)
  return (
    <Table
      aria-label="Discrepancias"
      aria-busy={isPending || isPlaceholderData}
      className={cn(isPlaceholderData && "opacity-60 transition-opacity")}
    >
      <TableHeader className="bg-muted/40">
        <TableRow className="hover:bg-transparent">
          <TableHead className="px-4">Discrepancia</TableHead>
          {showOrder && <TableHead className="hidden px-4 md:table-cell">Orden</TableHead>}
          {showCustomer && <TableHead className="hidden px-4 lg:table-cell">Cliente</TableHead>}
          <TableHead className="px-4">Producto</TableHead>
          <TableHead className="px-4 text-right">Cantidad</TableHead>
          <TableHead className="px-4">Estado</TableHead>
          <TableHead className="hidden px-4 xl:table-cell">Resolución</TableHead>
          {onResolve && (
            <TableHead className="px-4">
              <span className="sr-only">Acciones</span>
            </TableHead>
          )}
        </TableRow>
      </TableHeader>
      <TableBody>
        {isPending ? (
          <TableSkeletonRows columns={columns} />
        ) : (
          items.map((item) => (
            <TableRow key={item.id}>
              <TableCell className="px-4 py-3">
                <div className="flex flex-col gap-1">
                  <span className="font-mono text-sm font-medium">{item.number}</span>
                  <DiscrepancyTypeBadge type={item.discrepancy_type} />
                </div>
              </TableCell>
              {showOrder && (
                <TableCell className="hidden px-4 py-3 md:table-cell">
                  <Link
                    to={`/ordenes-recepcion/${item.receipt_order_id}`}
                    className="font-mono text-sm hover:underline"
                  >
                    {item.receipt_order_number}
                  </Link>
                  {item.receipt_id && item.receipt_number && (
                    <div className="text-xs text-muted-foreground">
                      <Link to={`/recepciones/${item.receipt_id}`} className="hover:underline">
                        {item.receipt_number}
                      </Link>
                    </div>
                  )}
                </TableCell>
              )}
              {showCustomer && (
                <TableCell className="hidden max-w-48 truncate px-4 py-3 lg:table-cell">
                  {item.customer_name}
                </TableCell>
              )}
              <TableCell className="px-4 py-3">
                <div className="flex min-w-0 flex-col gap-0.5">
                  <span className="max-w-64 truncate">{item.product_name}</span>
                  <span className="font-mono text-xs text-muted-foreground">
                    {item.product_sku}
                    {item.lot_code && ` · Lote ${item.lot_code}`}
                    {item.serial_number && ` · Serie ${item.serial_number}`}
                    {item.location_code && ` · ${item.location_code}`}
                  </span>
                </div>
              </TableCell>
              <TableCell className="px-4 py-3 text-right tabular-nums">
                {formatQuantity(item.quantity)}
              </TableCell>
              <TableCell className="px-4 py-3">
                <DiscrepancyStatusBadge status={item.status} />
              </TableCell>
              <TableCell className="hidden max-w-64 px-4 py-3 text-sm xl:table-cell">
                {item.resolution ? (
                  <div className="flex flex-col gap-0.5">
                    <span>{DISCREPANCY_RESOLUTION_LABELS[item.resolution]}</span>
                    <span className="truncate text-xs text-muted-foreground">
                      {item.resolved_by?.full_name ?? "—"} · {formatDateTime(item.resolved_at)}
                    </span>
                    {item.resolution_notes && (
                      <span className="truncate text-xs text-muted-foreground">
                        {item.resolution_notes}
                      </span>
                    )}
                  </div>
                ) : (
                  <span className="text-muted-foreground">Pendiente</span>
                )}
              </TableCell>
              {onResolve && (
                <TableCell className="px-4 py-3 text-right">
                  {item.status === "OPEN" && (
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => onResolve(item)}
                      aria-label={`Resolver ${item.number}`}
                    >
                      <CircleCheck aria-hidden="true" />
                      Resolver
                    </Button>
                  )}
                </TableCell>
              )}
            </TableRow>
          ))
        )}
      </TableBody>
    </Table>
  )
}
