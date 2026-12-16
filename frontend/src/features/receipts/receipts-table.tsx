import { Link } from "react-router"

import { TableSkeletonRows } from "@/components/data-states"
import { ToneBadge } from "@/components/status-badge"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { formatDateTime, pluralize } from "@/lib/format"
import { cn } from "@/lib/utils"
import type { Receipt } from "@/types/receipts"

interface ReceiptsTableProps {
  items: Receipt[]
  isPending?: boolean
  isPlaceholderData?: boolean
  showOrder?: boolean
  showCustomer?: boolean
}

/** Tabla de recepciones registradas. */
export function ReceiptsTable({
  items,
  isPending = false,
  isPlaceholderData = false,
  showOrder = false,
  showCustomer = false,
}: ReceiptsTableProps) {
  const columns = 4 + (showOrder ? 1 : 0) + (showCustomer ? 1 : 0)
  return (
    <Table
      aria-label="Recepciones"
      aria-busy={isPending || isPlaceholderData}
      className={cn(isPlaceholderData && "opacity-60 transition-opacity")}
    >
      <TableHeader className="bg-muted/40">
        <TableRow className="hover:bg-transparent">
          <TableHead className="px-4">Recepción</TableHead>
          {showOrder && <TableHead className="px-4">Orden</TableHead>}
          {showCustomer && <TableHead className="hidden px-4 md:table-cell">Cliente</TableHead>}
          <TableHead className="hidden px-4 sm:table-cell">Ubicación</TableHead>
          <TableHead className="hidden px-4 lg:table-cell">Recibido por</TableHead>
          <TableHead className="px-4">Detalle</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {isPending ? (
          <TableSkeletonRows columns={columns} />
        ) : (
          items.map((receipt) => {
            const open = receipt.discrepancies.filter((item) => item.status === "OPEN").length
            return (
              <TableRow key={receipt.id}>
                <TableCell className="px-4 py-3">
                  <div className="flex flex-col gap-0.5">
                    <Link
                      to={`/recepciones/${receipt.id}`}
                      className="font-mono font-medium hover:underline"
                    >
                      {receipt.number}
                    </Link>
                    <span className="text-xs text-muted-foreground">
                      {formatDateTime(receipt.received_at)}
                    </span>
                  </div>
                </TableCell>
                {showOrder && (
                  <TableCell className="px-4 py-3">
                    <Link
                      to={`/ordenes-recepcion/${receipt.receipt_order_id}`}
                      className="font-mono text-sm hover:underline"
                    >
                      {receipt.receipt_order_number}
                    </Link>
                  </TableCell>
                )}
                {showCustomer && (
                  <TableCell className="hidden max-w-56 truncate px-4 py-3 md:table-cell">
                    {receipt.customer_name}
                  </TableCell>
                )}
                <TableCell className="hidden px-4 py-3 font-mono text-sm sm:table-cell">
                  {receipt.location_code}
                </TableCell>
                <TableCell className="hidden px-4 py-3 lg:table-cell">
                  {receipt.received_by?.full_name ?? "—"}
                </TableCell>
                <TableCell className="px-4 py-3">
                  <div className="flex flex-wrap items-center gap-1.5 text-sm">
                    <span>{pluralize(receipt.lines.length, "línea", "líneas")}</span>
                    {receipt.evidences.length > 0 && (
                      <ToneBadge tone="neutral">
                        {pluralize(receipt.evidences.length, "evidencia", "evidencias")}
                      </ToneBadge>
                    )}
                    {open > 0 && (
                      <ToneBadge tone="warning">
                        {pluralize(open, "discrepancia abierta", "discrepancias abiertas")}
                      </ToneBadge>
                    )}
                  </div>
                </TableCell>
              </TableRow>
            )
          })
        )}
      </TableBody>
    </Table>
  )
}
