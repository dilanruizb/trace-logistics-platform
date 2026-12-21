import { ArrowLeft } from "lucide-react"
import { useState } from "react"
import { Link, useParams } from "react-router"
import { TimelineButton } from "@/features/traceability/trace-links"
import { ReportIncidentButton } from "@/features/incidents/report-incident-button"

import { AuditCard } from "@/components/audit-info"
import { EmptyState, QueryError } from "@/components/data-states"
import { DetailList } from "@/components/detail-list"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { useAuth } from "@/features/auth/auth-context"
import { useCustomerScope } from "@/features/customers/use-customers"
import { DiscrepanciesTable } from "@/features/discrepancies/discrepancies-table"
import { ResolveDiscrepancyDialog } from "@/features/discrepancies/resolve-discrepancy-dialog"
import { EvidencesSection } from "@/features/receipts/evidences-section"
import { useReceipt } from "@/features/receipts/use-receipts"
import { formatDateTime } from "@/lib/format"
import { formatQuantity } from "@/lib/quantity"
import type { Discrepancy } from "@/types/discrepancies"

export function ReceiptDetailPage() {
  const { receiptId = "" } = useParams()
  const { hasPermission } = useAuth()
  const scope = useCustomerScope()
  const { data: receipt, error, isPending, isError, isFetching, refetch } = useReceipt(receiptId)
  const [resolving, setResolving] = useState<Discrepancy | null>(null)

  const back = (
    <Button variant="ghost" size="sm" asChild className="w-fit">
      <Link to="/recepciones">
        <ArrowLeft aria-hidden="true" />
        Recepciones
      </Link>
    </Button>
  )

  if (isPending) {
    return (
      <div className="flex flex-col gap-6">
        {back}
        <span role="status" className="sr-only">
          Cargando recepción…
        </span>
        <Skeleton className="h-8 w-64" />
        <Skeleton className="h-48 w-full" />
      </div>
    )
  }
  if (isError) {
    return (
      <div className="flex flex-col gap-6">
        {back}
        <QueryError
          title="No se pudo cargar la recepción."
          error={error}
          onRetry={() => void refetch()}
          retrying={isFetching}
        />
      </div>
    )
  }

  const canResolve = !scope.isExternal && hasPermission("discrepancies.resolve")
  const canUpload = !scope.isExternal && hasPermission("receipts.create")

  return (
    <div className="flex flex-col gap-6">
      {back}
      <div className="flex flex-col gap-3 lg:flex-row lg:items-end lg:justify-between">
        <div className="flex flex-col gap-1">
          <h1 className="font-mono text-2xl font-semibold tracking-tight">{receipt.number}</h1>
          <p className="text-sm text-muted-foreground">
            {receipt.customer_name} · Orden{" "}
            <Link
              to={`/ordenes-recepcion/${receipt.receipt_order_id}`}
              className="font-mono hover:underline"
            >
              {receipt.receipt_order_number}
            </Link>
          </p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <TimelineButton kind="receipt" id={receipt.id} />
          <ReportIncidentButton
            type="RECEIPT"
            id={receipt.id}
            number={receipt.number}
            customerId={receipt.customer_id}
          />
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Card className="gap-4">
          <CardHeader>
            <CardTitle className="text-base">Datos de la recepción</CardTitle>
          </CardHeader>
          <CardContent>
            <DetailList
              items={[
                { label: "Cliente", value: receipt.customer_name },
                { label: "Orden", value: receipt.receipt_order_number },
                {
                  label: "Ubicación",
                  value: <span className="font-mono">{receipt.location_code}</span>,
                },
                { label: "Recibida", value: formatDateTime(receipt.received_at) },
                { label: "Recibida por", value: receipt.received_by?.full_name },
                { label: "Observaciones", value: receipt.notes, wide: true },
              ]}
            />
          </CardContent>
        </Card>
        <AuditCard record={receipt} />
      </div>

      <Card className="gap-4">
        <CardHeader>
          <CardTitle className="text-base">Líneas recibidas</CardTitle>
        </CardHeader>
        <CardContent className="px-0">
          <Table aria-label="Líneas recibidas">
            <TableHeader className="bg-muted/40">
              <TableRow className="hover:bg-transparent">
                <TableHead className="px-4">Producto</TableHead>
                <TableHead className="px-4 text-right">Buena</TableHead>
                <TableHead className="px-4 text-right">Aceptada</TableHead>
                <TableHead className="px-4 text-right">Sobrante</TableHead>
                <TableHead className="px-4 text-right">Dañada</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {receipt.lines.map((line) => (
                <TableRow key={line.id}>
                  <TableCell className="px-4 py-3">
                    <div className="flex min-w-0 flex-col gap-0.5">
                      <span className="max-w-72 truncate">
                        {line.product_name}
                        {line.order_line_id === null && (
                          <span className="ml-2 text-xs text-amber-700 dark:text-amber-300">
                            (no esperado)
                          </span>
                        )}
                      </span>
                      <span className="font-mono text-xs text-muted-foreground">
                        {line.product_sku}
                        {line.lot_code && ` · Lote ${line.lot_code}`}
                      </span>
                      {line.serial_numbers.length > 0 && (
                        <span className="font-mono text-xs break-all text-muted-foreground">
                          Series: {line.serial_numbers.join(", ")}
                        </span>
                      )}
                      {line.notes && (
                        <span className="text-xs text-muted-foreground">{line.notes}</span>
                      )}
                    </div>
                  </TableCell>
                  <TableCell className="px-4 py-3 text-right tabular-nums">
                    {formatQuantity(line.quantity)}
                  </TableCell>
                  <TableCell className="px-4 py-3 text-right tabular-nums">
                    {formatQuantity(line.accepted_quantity)}
                  </TableCell>
                  <TableCell className="px-4 py-3 text-right tabular-nums">
                    {formatQuantity(line.overage_quantity)}
                  </TableCell>
                  <TableCell className="px-4 py-3 text-right tabular-nums">
                    {formatQuantity(line.damaged_quantity)}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>

      <Card className="gap-4">
        <CardHeader>
          <CardTitle className="text-base">Evidencias</CardTitle>
        </CardHeader>
        <CardContent>
          <EvidencesSection receipt={receipt} canUpload={canUpload} />
        </CardContent>
      </Card>

      <Card className="gap-4">
        <CardHeader>
          <CardTitle className="text-base">Discrepancias</CardTitle>
        </CardHeader>
        <CardContent className="px-0">
          {receipt.discrepancies.length === 0 ? (
            <EmptyState title="La recepción no generó discrepancias." />
          ) : (
            <DiscrepanciesTable
              items={receipt.discrepancies}
              onResolve={canResolve ? setResolving : undefined}
            />
          )}
        </CardContent>
      </Card>

      <ResolveDiscrepancyDialog discrepancy={resolving} onClose={() => setResolving(null)} />
    </div>
  )
}
