import { ArrowLeft, Ban, PackageCheck } from "lucide-react"
import { useState } from "react"
import { Link, useParams } from "react-router"

import { AuditCard } from "@/components/audit-info"
import { QueryError } from "@/components/data-states"
import { DetailList } from "@/components/detail-list"
import { TransferStatusBadge } from "@/components/inventory-badges"
import { ReasonDialog, type ReasonRequest } from "@/components/reason-dialog"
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
import { ReceiveTransferDialog } from "@/features/transfers/receive-transfer-dialog"
import { useCancelTransfer, useTransfer } from "@/features/transfers/use-transfers"
import { formatDateTime } from "@/lib/format"
import { formatQuantity } from "@/lib/quantity"

export function TransferDetailPage() {
  const { transferId = "" } = useParams()
  const { hasPermission } = useAuth()
  const scope = useCustomerScope()
  const { data: transfer, error, isPending, isError, isFetching, refetch } = useTransfer(transferId)
  const cancel = useCancelTransfer()
  const [receiving, setReceiving] = useState(false)
  const [reason, setReason] = useState<ReasonRequest | null>(null)

  const back = (
    <Button variant="ghost" size="sm" asChild className="w-fit">
      <Link to="/transferencias">
        <ArrowLeft aria-hidden="true" />
        Transferencias
      </Link>
    </Button>
  )

  if (isPending) {
    return (
      <div className="flex flex-col gap-6">
        {back}
        <span role="status" className="sr-only">
          Cargando transferencia…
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
          title="No se pudo cargar la transferencia."
          error={error}
          onRetry={() => void refetch()}
          retrying={isFetching}
        />
      </div>
    )
  }

  const canOperate =
    !scope.isExternal &&
    hasPermission("inventory.move") &&
    hasPermission("warehouses.read") &&
    transfer.status === "IN_TRANSIT"

  return (
    <div className="flex flex-col gap-6">
      {back}
      <div className="flex flex-col gap-3 lg:flex-row lg:items-end lg:justify-between">
        <div className="flex min-w-0 flex-col gap-1">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="font-mono text-2xl font-semibold tracking-tight">{transfer.number}</h1>
            <TransferStatusBadge status={transfer.status} />
          </div>
          <p className="text-sm text-muted-foreground">
            {transfer.customer_name} · {transfer.from_warehouse_code} → {transfer.to_warehouse_code}
          </p>
        </div>
        {canOperate && (
          <div className="flex shrink-0 flex-wrap items-center gap-2">
            <Button onClick={() => setReceiving(true)}>
              <PackageCheck aria-hidden="true" />
              Recibir
            </Button>
            <Button
              variant="outline"
              onClick={() =>
                setReason({
                  title: `¿Cancelar la transferencia ${transfer.number}?`,
                  description:
                    "La mercadería vuelve disponible a sus ubicaciones de origen. La operación queda registrada.",
                  confirmLabel: "Cancelar transferencia",
                  destructive: true,
                  onConfirm: (text) => cancel.mutateAsync({ id: transfer.id, reason: text ?? "" }),
                })
              }
            >
              <Ban aria-hidden="true" />
              Cancelar
            </Button>
          </div>
        )}
      </div>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Card className="gap-4">
          <CardHeader>
            <CardTitle className="text-base">Datos de la transferencia</CardTitle>
          </CardHeader>
          <CardContent>
            <DetailList
              items={[
                { label: "Cliente", value: transfer.customer_name },
                {
                  label: "Destino",
                  value: (
                    <span className="font-mono">
                      {transfer.to_warehouse_code} · {transfer.to_location_code}
                    </span>
                  ),
                },
                { label: "Despachada", value: formatDateTime(transfer.dispatched_at) },
                { label: "Despachada por", value: transfer.dispatched_by?.full_name },
                {
                  label: "Recibida",
                  value: transfer.received_at ? formatDateTime(transfer.received_at) : null,
                },
                { label: "Recibida por", value: transfer.received_by?.full_name },
                { label: "Observaciones", value: transfer.notes, wide: true },
              ]}
            />
          </CardContent>
        </Card>
        <AuditCard record={transfer} />
      </div>

      <Card className="gap-4">
        <CardHeader>
          <CardTitle className="text-base">Líneas</CardTitle>
        </CardHeader>
        <CardContent className="px-0">
          <Table aria-label="Líneas de la transferencia">
            <TableHeader className="bg-muted/40">
              <TableRow className="hover:bg-transparent">
                <TableHead className="px-4">Producto</TableHead>
                <TableHead className="px-4">Origen</TableHead>
                <TableHead className="px-4 text-right">Cantidad</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {transfer.lines.map((line) => (
                <TableRow key={line.id}>
                  <TableCell className="px-4 py-3">
                    <div className="flex flex-col gap-0.5">
                      <span className="max-w-72 truncate">{line.product_name}</span>
                      <span className="font-mono text-xs text-muted-foreground">
                        {line.product_sku}
                        {line.lot_code && ` · Lote ${line.lot_code}`}
                        {line.serial_number && ` · Serie ${line.serial_number}`}
                      </span>
                    </div>
                  </TableCell>
                  <TableCell className="px-4 py-3 font-mono text-sm">
                    {line.from_location_code}
                  </TableCell>
                  <TableCell className="px-4 py-3 text-right tabular-nums">
                    {formatQuantity(line.quantity)}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>

      <ReceiveTransferDialog transfer={transfer} open={receiving} onOpenChange={setReceiving} />
      <ReasonDialog request={reason} onClose={() => setReason(null)} />
    </div>
  )
}
