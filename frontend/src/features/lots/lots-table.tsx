import { MoreHorizontal, Pencil } from "lucide-react"
import { Link } from "react-router"

import { TableSkeletonRows } from "@/components/data-states"
import { LotStatusBadge, ToneBadge } from "@/components/status-badge"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { isLotReactivation, LOT_STATUS_ACTIONS, lotStatusTargets } from "@/features/lots/lot-status"
import { formatPlainDate } from "@/lib/catalog-labels"
import { TrajectoryIconLink } from "@/features/traceability/trace-links"
import { cn } from "@/lib/utils"
import type { Lot, LotStatus } from "@/types/lots"

interface LotsTableProps {
  lots: Lot[]
  loading: boolean
  stale?: boolean
  /** Oculta las columnas de producto y cliente (vista dentro del producto). */
  hideProduct?: boolean
  canManage: boolean
  /** Permiso para reactivar lotes bloqueados o en cuarentena (`lots.release`). */
  canRelease: boolean
  onEdit: (lot: Lot) => void
  onStatus: (lot: Lot, status: LotStatus) => void
}

export function LotsTable({
  lots,
  loading,
  stale,
  hideProduct,
  canManage,
  canRelease,
  onEdit,
  onStatus,
}: LotsTableProps) {
  const columns = hideProduct ? 5 : 7
  return (
    <Table
      aria-label="Lotes"
      aria-busy={loading || stale}
      className={cn(stale && "opacity-60 transition-opacity")}
    >
      <TableHeader className="bg-muted/40">
        <TableRow className="hover:bg-transparent">
          <TableHead className="px-4">Lote</TableHead>
          {!hideProduct && <TableHead className="px-4">Producto</TableHead>}
          {!hideProduct && <TableHead className="hidden px-4 lg:table-cell">Cliente</TableHead>}
          <TableHead className="hidden px-4 md:table-cell">Fabricación</TableHead>
          <TableHead className="px-4">Vencimiento</TableHead>
          <TableHead className="px-4">Estado</TableHead>
          <TableHead className="px-4">
            <span className="sr-only">Acciones</span>
          </TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {loading ? (
          <TableSkeletonRows columns={columns} />
        ) : (
          lots.map((lot) => (
            <TableRow key={lot.id}>
              <TableCell className="px-4 py-3 font-mono text-xs">{lot.lot_code}</TableCell>
              {!hideProduct && (
                <TableCell className="px-4 py-3">
                  <div className="flex flex-col gap-0.5">
                    <Link
                      to={`/productos/${lot.product_id}`}
                      className="max-w-64 truncate font-medium hover:underline"
                    >
                      {lot.product_name}
                    </Link>
                    <span className="font-mono text-xs text-muted-foreground">
                      {lot.product_sku}
                    </span>
                  </div>
                </TableCell>
              )}
              {!hideProduct && (
                <TableCell className="hidden max-w-48 truncate px-4 py-3 lg:table-cell">
                  {lot.customer_name}
                </TableCell>
              )}
              <TableCell className="hidden px-4 py-3 text-muted-foreground md:table-cell">
                {formatPlainDate(lot.manufactured_on)}
              </TableCell>
              <TableCell className="px-4 py-3">
                <div className="flex items-center gap-2">
                  <span>{formatPlainDate(lot.expires_on)}</span>
                  {lot.is_expired && <ToneBadge tone="danger">Vencido</ToneBadge>}
                </div>
              </TableCell>
              <TableCell className="px-4 py-3">
                <LotStatusBadge status={lot.status} />
              </TableCell>
              <TableCell className="px-4 py-3 text-right">
                <div className="flex items-center justify-end gap-1">
                  <TrajectoryIconLink subject="lot" id={lot.id} name={lot.lot_code} />
                  {canManage && (
                    <DropdownMenu>
                      <DropdownMenuTrigger asChild>
                        <Button
                          variant="ghost"
                          size="icon-sm"
                          aria-label={`Acciones para el lote ${lot.lot_code}`}
                        >
                          <MoreHorizontal aria-hidden="true" />
                        </Button>
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="end">
                        <DropdownMenuItem onSelect={() => onEdit(lot)}>
                          <Pencil aria-hidden="true" />
                          Editar
                        </DropdownMenuItem>
                        <DropdownMenuSeparator />
                        {lotStatusTargets(lot.status, canRelease).map((status) => (
                          <DropdownMenuItem
                            key={status}
                            variant={
                              status === "BLOCKED" || status === "INACTIVE"
                                ? "destructive"
                                : "default"
                            }
                            onSelect={() => onStatus(lot, status)}
                          >
                            {isLotReactivation(lot.status, status)
                              ? "Reactivar"
                              : LOT_STATUS_ACTIONS[status]}
                          </DropdownMenuItem>
                        ))}
                      </DropdownMenuContent>
                    </DropdownMenu>
                  )}
                </div>
              </TableCell>
            </TableRow>
          ))
        )}
      </TableBody>
    </Table>
  )
}
