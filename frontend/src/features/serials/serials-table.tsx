import { MoreHorizontal, Pencil } from "lucide-react"
import { Link } from "react-router"

import { TableSkeletonRows } from "@/components/data-states"
import { SerialStatusBadge } from "@/components/status-badge"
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
import {
  isSerialReactivation,
  SERIAL_STATUS_ACTIONS,
  serialStatusTargets,
} from "@/features/serials/serial-status"
import { formatDateTime } from "@/lib/format"
import { TrajectoryIconLink } from "@/features/traceability/trace-links"
import { cn } from "@/lib/utils"
import type { Serial, SerialStatus } from "@/types/serials"

interface SerialsTableProps {
  serials: Serial[]
  loading: boolean
  stale?: boolean
  hideProduct?: boolean
  canManage: boolean
  /** Permiso para reactivar series bloqueadas (`lots.release`). */
  canRelease: boolean
  onEdit: (serial: Serial) => void
  onStatus: (serial: Serial, status: SerialStatus) => void
}

export function SerialsTable({
  serials,
  loading,
  stale,
  hideProduct,
  canManage,
  canRelease,
  onEdit,
  onStatus,
}: SerialsTableProps) {
  const columns = hideProduct ? 4 : 6
  return (
    <Table
      aria-label="Números de serie"
      aria-busy={loading || stale}
      className={cn(stale && "opacity-60 transition-opacity")}
    >
      <TableHeader className="bg-muted/40">
        <TableRow className="hover:bg-transparent">
          <TableHead className="px-4">Número de serie</TableHead>
          {!hideProduct && <TableHead className="px-4">Producto</TableHead>}
          {!hideProduct && <TableHead className="hidden px-4 lg:table-cell">Cliente</TableHead>}
          <TableHead className="hidden px-4 md:table-cell">Registrado</TableHead>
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
          serials.map((serial) => (
            <TableRow key={serial.id}>
              <TableCell className="px-4 py-3 font-mono text-xs">{serial.serial_number}</TableCell>
              {!hideProduct && (
                <TableCell className="px-4 py-3">
                  <div className="flex flex-col gap-0.5">
                    <Link
                      to={`/productos/${serial.product_id}`}
                      className="max-w-64 truncate font-medium hover:underline"
                    >
                      {serial.product_name}
                    </Link>
                    <span className="font-mono text-xs text-muted-foreground">
                      {serial.product_sku}
                    </span>
                  </div>
                </TableCell>
              )}
              {!hideProduct && (
                <TableCell className="hidden max-w-48 truncate px-4 py-3 lg:table-cell">
                  {serial.customer_name}
                </TableCell>
              )}
              <TableCell className="hidden px-4 py-3 text-muted-foreground md:table-cell">
                {formatDateTime(serial.registered_at)}
              </TableCell>
              <TableCell className="px-4 py-3">
                <SerialStatusBadge status={serial.status} />
              </TableCell>
              <TableCell className="px-4 py-3 text-right">
                <div className="flex items-center justify-end gap-1">
                  <TrajectoryIconLink subject="serial" id={serial.id} name={serial.serial_number} />
                  {canManage && (
                    <DropdownMenu>
                      <DropdownMenuTrigger asChild>
                        <Button
                          variant="ghost"
                          size="icon-sm"
                          aria-label={`Acciones para el número de serie ${serial.serial_number}`}
                        >
                          <MoreHorizontal aria-hidden="true" />
                        </Button>
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="end">
                        <DropdownMenuItem onSelect={() => onEdit(serial)}>
                          <Pencil aria-hidden="true" />
                          Editar
                        </DropdownMenuItem>
                        <DropdownMenuSeparator />
                        {serialStatusTargets(serial.status, canRelease).map((status) => (
                          <DropdownMenuItem
                            key={status}
                            variant={status === "ACTIVE" ? "default" : "destructive"}
                            onSelect={() => onStatus(serial, status)}
                          >
                            {isSerialReactivation(serial.status, status)
                              ? "Reactivar"
                              : SERIAL_STATUS_ACTIONS[status]}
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
