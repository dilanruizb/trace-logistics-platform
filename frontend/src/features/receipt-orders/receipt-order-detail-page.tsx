import { ArrowLeft, Ban, Lock, PackagePlus, Pencil } from "lucide-react"
import { useState } from "react"
import { Link, useParams } from "react-router"

import { AuditCard } from "@/components/audit-info"
import { ConfirmDialog, type ConfirmRequest } from "@/components/confirm-dialog"
import { EmptyState, QueryError } from "@/components/data-states"
import { DetailList } from "@/components/detail-list"
import { ReceiptOrderStatusBadge } from "@/components/inventory-badges"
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
import { DiscrepanciesTable } from "@/features/discrepancies/discrepancies-table"
import { ResolveDiscrepancyDialog } from "@/features/discrepancies/resolve-discrepancy-dialog"
import { useDiscrepancies } from "@/features/discrepancies/use-discrepancies"
import { isReceivable } from "@/features/receipt-orders/receipt-order-status"
import { ReceiptOrderHeaderDialog } from "@/features/receipt-orders/receipt-order-header-dialog"
import {
  useCancelReceiptOrder,
  useCloseReceiptOrder,
  useReceiptOrder,
} from "@/features/receipt-orders/use-receipt-orders"
import { ReceiptsTable } from "@/features/receipts/receipts-table"
import { useReceipts } from "@/features/receipts/use-receipts"
import { formatPlainDate, TRACKING_LABELS } from "@/lib/catalog-labels"
import { formatQuantity, isPositive } from "@/lib/quantity"
import type { Discrepancy } from "@/types/discrepancies"

export function ReceiptOrderDetailPage() {
  const { orderId = "" } = useParams()
  const { hasPermission } = useAuth()
  const scope = useCustomerScope()
  const { data: order, error, isPending, isError, isFetching, refetch } = useReceiptOrder(orderId)
  const receipts = useReceipts({ receipt_order_id: orderId, page: 1, page_size: 100 })
  const discrepancies = useDiscrepancies({ receipt_order_id: orderId, page: 1, page_size: 100 })
  const cancel = useCancelReceiptOrder()
  const close = useCloseReceiptOrder()
  const [editing, setEditing] = useState(false)
  const [confirm, setConfirm] = useState<ConfirmRequest | null>(null)
  const [reason, setReason] = useState<ReasonRequest | null>(null)
  const [resolving, setResolving] = useState<Discrepancy | null>(null)

  const back = (
    <Button variant="ghost" size="sm" asChild className="w-fit">
      <Link to="/ordenes-recepcion">
        <ArrowLeft aria-hidden="true" />
        Órdenes de recepción
      </Link>
    </Button>
  )

  if (isPending) {
    return (
      <div className="flex flex-col gap-6">
        {back}
        <span role="status" className="sr-only">
          Cargando orden de recepción…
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
          title="No se pudo cargar la orden de recepción."
          error={error}
          onRetry={() => void refetch()}
          retrying={isFetching}
        />
      </div>
    )
  }

  const canOperate = hasPermission("receipts.create")
  const canReceive = canOperate && hasPermission("warehouses.read") && !scope.isExternal
  const canResolve = !scope.isExternal && hasPermission("discrepancies.resolve")
  const editable = order.status === "OPEN" && order.receipts_count === 0
  const pendingLines = order.lines.filter((line) => isPositive(line.pending_quantity)).length

  return (
    <div className="flex flex-col gap-6">
      {back}
      <div className="flex flex-col gap-3 lg:flex-row lg:items-end lg:justify-between">
        <div className="flex min-w-0 flex-col gap-1">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="font-mono text-2xl font-semibold tracking-tight">{order.number}</h1>
            <ReceiptOrderStatusBadge status={order.status} />
          </div>
          <p className="text-sm text-muted-foreground">
            {order.customer_name} · {order.supplier_name} · Depósito {order.warehouse_code}
          </p>
        </div>
        {canOperate && (
          <div className="flex shrink-0 flex-wrap items-center gap-2">
            {canReceive && isReceivable(order) && (
              <Button asChild>
                <Link to={`/ordenes-recepcion/${order.id}/recibir`}>
                  <PackagePlus aria-hidden="true" />
                  Registrar recepción
                </Link>
              </Button>
            )}
            {editable && (
              <Button variant="outline" onClick={() => setEditing(true)}>
                <Pencil aria-hidden="true" />
                Editar
              </Button>
            )}
            {isReceivable(order) && (
              <Button
                variant="outline"
                onClick={() =>
                  setReason({
                    title: `¿Cerrar la orden ${order.number}?`,
                    description:
                      pendingLines > 0
                        ? `Se registrarán discrepancias de faltante por lo pendiente (${pendingLines} ${pendingLines === 1 ? "línea" : "líneas"}) y la orden no admitirá más recepciones.`
                        : "La orden no admitirá más recepciones.",
                    confirmLabel: "Cerrar orden",
                    destructive: true,
                    onConfirm: (text) => close.mutateAsync({ id: order.id, reason: text ?? "" }),
                  })
                }
              >
                <Lock aria-hidden="true" />
                Cerrar
              </Button>
            )}
            {editable && (
              <Button
                variant="outline"
                onClick={() =>
                  setConfirm({
                    title: `¿Cancelar la orden ${order.number}?`,
                    description:
                      "La orden quedará cancelada y no admitirá recepciones. Esta acción no se puede deshacer.",
                    confirmLabel: "Cancelar orden",
                    destructive: true,
                    onConfirm: () => cancel.mutateAsync(order.id),
                  })
                }
              >
                <Ban aria-hidden="true" />
                Cancelar orden
              </Button>
            )}
          </div>
        )}
      </div>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Card className="gap-4">
          <CardHeader>
            <CardTitle className="text-base">Datos de la orden</CardTitle>
          </CardHeader>
          <CardContent>
            <DetailList
              items={[
                { label: "Cliente", value: order.customer_name },
                { label: "Depósito", value: order.warehouse_code },
                { label: "Proveedor", value: order.supplier_name },
                { label: "Referencia del proveedor", value: order.supplier_reference },
                { label: "Fecha esperada", value: formatPlainDate(order.expected_date) },
                {
                  label: "Recepciones",
                  value: order.receipts_count.toLocaleString("es-AR"),
                },
                {
                  label: "Discrepancias abiertas",
                  value: order.open_discrepancies_count.toLocaleString("es-AR"),
                },
                { label: "Observaciones", value: order.notes, wide: true },
              ]}
            />
          </CardContent>
        </Card>
        <AuditCard record={order} />
      </div>

      <Card className="gap-4">
        <CardHeader>
          <CardTitle className="text-base">Líneas</CardTitle>
        </CardHeader>
        <CardContent className="px-0">
          <Table aria-label="Líneas de la orden">
            <TableHeader className="bg-muted/40">
              <TableRow className="hover:bg-transparent">
                <TableHead className="px-4">Producto</TableHead>
                <TableHead className="px-4 text-right">Esperado</TableHead>
                <TableHead className="px-4 text-right">Aceptado</TableHead>
                <TableHead className="px-4 text-right">Dañado</TableHead>
                <TableHead className="px-4 text-right">Sobrante</TableHead>
                <TableHead className="px-4 text-right">Pendiente</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {order.lines.map((line) => (
                <TableRow key={line.id}>
                  <TableCell className="px-4 py-3">
                    <div className="flex min-w-0 flex-col gap-0.5">
                      <span className="max-w-72 truncate">{line.product_name}</span>
                      <span className="font-mono text-xs text-muted-foreground">
                        {line.product_sku} · {TRACKING_LABELS[line.tracking_type]}
                      </span>
                      {line.notes && (
                        <span className="text-xs text-muted-foreground">{line.notes}</span>
                      )}
                    </div>
                  </TableCell>
                  <TableCell className="px-4 py-3 text-right tabular-nums">
                    {formatQuantity(line.expected_quantity)}
                  </TableCell>
                  <TableCell className="px-4 py-3 text-right tabular-nums">
                    {formatQuantity(line.accepted_quantity)}
                  </TableCell>
                  <TableCell className="px-4 py-3 text-right tabular-nums">
                    {formatQuantity(line.damaged_quantity)}
                  </TableCell>
                  <TableCell className="px-4 py-3 text-right tabular-nums">
                    {formatQuantity(line.overage_quantity)}
                  </TableCell>
                  <TableCell className="px-4 py-3 text-right font-medium tabular-nums">
                    {formatQuantity(line.pending_quantity)}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>

      <Card className="gap-4">
        <CardHeader>
          <CardTitle className="text-base">Recepciones registradas</CardTitle>
        </CardHeader>
        <CardContent className="px-0">
          {receipts.isError ? (
            <div className="px-4">
              <QueryError
                title="No se pudieron cargar las recepciones."
                error={receipts.error}
                onRetry={() => void receipts.refetch()}
                retrying={receipts.isFetching}
              />
            </div>
          ) : !receipts.isPending && (receipts.data?.items.length ?? 0) === 0 ? (
            <EmptyState title="Todavía no se registraron recepciones para esta orden." />
          ) : (
            <ReceiptsTable items={receipts.data?.items ?? []} isPending={receipts.isPending} />
          )}
        </CardContent>
      </Card>

      <Card className="gap-4">
        <CardHeader>
          <CardTitle className="text-base">Discrepancias</CardTitle>
        </CardHeader>
        <CardContent className="px-0">
          {discrepancies.isError ? (
            <div className="px-4">
              <QueryError
                title="No se pudieron cargar las discrepancias."
                error={discrepancies.error}
                onRetry={() => void discrepancies.refetch()}
                retrying={discrepancies.isFetching}
              />
            </div>
          ) : !discrepancies.isPending && (discrepancies.data?.items.length ?? 0) === 0 ? (
            <EmptyState title="La orden no tiene discrepancias." />
          ) : (
            <DiscrepanciesTable
              items={discrepancies.data?.items ?? []}
              isPending={discrepancies.isPending}
              onResolve={canResolve ? setResolving : undefined}
            />
          )}
        </CardContent>
      </Card>

      <ReceiptOrderHeaderDialog order={order} open={editing} onOpenChange={setEditing} />
      <ConfirmDialog request={confirm} onClose={() => setConfirm(null)} />
      <ReasonDialog request={reason} onClose={() => setReason(null)} />
      <ResolveDiscrepancyDialog discrepancy={resolving} onClose={() => setResolving(null)} />
    </div>
  )
}
