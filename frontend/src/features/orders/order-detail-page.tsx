import { ArrowLeft, Ban, CircleSlash, Info, PackageOpen, RefreshCcw, Truck } from "lucide-react"
import { useState } from "react"
import { Link, useParams } from "react-router"
import { TimelineButton } from "@/features/traceability/trace-links"
import { ReportIncidentButton } from "@/features/incidents/report-incident-button"

import { AuditCard } from "@/components/audit-info"
import { ConfirmDialog, type ConfirmRequest } from "@/components/confirm-dialog"
import { EmptyState, QueryError } from "@/components/data-states"
import { DetailList } from "@/components/detail-list"
import { OrderStatusBadge, PickingStatusBadge, PriorityBadge } from "@/components/order-badges"
import { ShipmentStatusBadge } from "@/components/shipment-badges"
import { ReasonDialog, type ReasonRequest } from "@/components/reason-dialog"
import { ToneBadge } from "@/components/status-badge"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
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
import { CloseShortDialog } from "@/features/orders/close-short-dialog"
import { CreatePickingDialog } from "@/features/orders/create-picking-dialog"
import { DispatchReadinessPanel } from "@/features/orders/dispatch-readiness"
import { OrderHistory } from "@/features/orders/order-history"
import {
  hasReservedToPick,
  hasUnreserved,
  openPickings,
  unreservedQuantity,
} from "@/features/orders/order-quantities"
import { ShipmentFormDialog } from "@/features/shipments/shipment-form-dialog"
import { useAllocateOrder, useCancelOrder, useOrder } from "@/features/orders/use-orders"
import { destinationAddress, destinationContact } from "@/features/requests/request-format"
import { formatPlainDate, TRACKING_LABELS } from "@/lib/catalog-labels"
import { ORDER_TYPE_LABELS } from "@/lib/order-labels"
import { formatQuantity, isPositive } from "@/lib/quantity"
import { cn } from "@/lib/utils"
import type { PickingStatus } from "@/types/picking"
import type { ShipmentStatus } from "@/types/shipments"

function Qty({ value, strong = false }: { value: string; strong?: boolean }) {
  return (
    <TableCell
      className={cn(
        "px-4 py-3 text-right tabular-nums",
        strong && "font-medium",
        !isPositive(value) && "text-muted-foreground"
      )}
    >
      {formatQuantity(value)}
    </TableCell>
  )
}

interface AllocationNotice {
  title: string
  items: string[]
}

export function OrderDetailPage() {
  const { orderId = "" } = useParams()
  const { hasPermission } = useAuth()
  const scope = useCustomerScope()
  const { data: order, error, isPending, isError, isFetching, refetch } = useOrder(orderId)
  const allocate = useAllocateOrder()
  const cancel = useCancelOrder()
  const [confirm, setConfirm] = useState<ConfirmRequest | null>(null)
  const [reason, setReason] = useState<ReasonRequest | null>(null)
  const [closingShort, setClosingShort] = useState(false)
  const [creatingPicking, setCreatingPicking] = useState(false)
  const [creatingShipment, setCreatingShipment] = useState(false)
  const [notice, setNotice] = useState<AllocationNotice | null>(null)

  const back = (
    <Button variant="ghost" size="sm" asChild className="w-fit">
      <Link to="/pedidos">
        <ArrowLeft aria-hidden="true" />
        Pedidos
      </Link>
    </Button>
  )

  if (isPending) {
    return (
      <div className="flex flex-col gap-6">
        {back}
        <span role="status" className="sr-only">
          Cargando pedido…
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
          title="No se pudo cargar el pedido."
          error={error}
          onRetry={() => void refetch()}
          retrying={isFetching}
        />
      </div>
    )
  }

  const internal = !scope.isExternal
  const cancelled = order.status === "CANCELLED"
  const canManage = internal && hasPermission("orders.manage") && !cancelled
  const canSeePicking = internal && hasPermission("picking.read")
  const canCreatePicking =
    internal &&
    hasPermission("picking.manage") &&
    hasPermission("warehouses.read") &&
    !cancelled &&
    hasReservedToPick(order)
  const canSeeReservations = hasPermission("inventory.read")
  const canSeeShipments = hasPermission("shipments.read")
  const canCreateShipment =
    internal &&
    hasPermission("shipments.manage") &&
    !cancelled &&
    order.status !== "SHIPPED" &&
    (order.ready_for_dispatch || order.status === "PARTIALLY_SHIPPED")
  const unreserved = hasUnreserved(order)
  const open = openPickings(order)

  return (
    <div className="flex flex-col gap-6">
      {back}
      <div className="flex flex-col gap-3 lg:flex-row lg:items-end lg:justify-between">
        <div className="flex min-w-0 flex-col gap-1">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="font-mono text-2xl font-semibold tracking-tight">{order.number}</h1>
            <OrderStatusBadge status={order.status} />
            <PriorityBadge priority={order.priority} />
            {order.ready_for_dispatch && <ToneBadge tone="success">Listo para despacho</ToneBadge>}
          </div>
          <p className="text-sm text-muted-foreground">
            {ORDER_TYPE_LABELS[order.order_type]} · {order.customer_name} · Depósito{" "}
            {order.warehouse_code}
          </p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <TimelineButton kind="order" id={order.id} />
          <ReportIncidentButton
            type="ORDER"
            id={order.id}
            number={order.number}
            customerId={order.customer_id}
          />
          {canCreatePicking && (
            <Button onClick={() => setCreatingPicking(true)}>
              <PackageOpen aria-hidden="true" />
              Crear orden de preparación
            </Button>
          )}
          {canCreateShipment && (
            <Button onClick={() => setCreatingShipment(true)}>
              <Truck aria-hidden="true" />
              Crear envío
            </Button>
          )}
          {canManage && unreserved && (
            <Button
              variant="outline"
              onClick={() =>
                setConfirm({
                  title: `¿Reasignar stock a ${order.number}?`,
                  description:
                    "Se intentará reservar lo pendiente sin reservar de cada línea con la existencia disponible (por vencimiento).",
                  confirmLabel: "Reasignar",
                  onConfirm: async () => {
                    const result = await allocate.mutateAsync(order.id)
                    const productOf = (lineId: string) =>
                      result.lines.find((line) => line.id === lineId)?.product_name ??
                      order.lines.find((line) => line.id === lineId)?.product_name
                    setNotice(
                      result.skipped.length > 0
                        ? {
                            title: `Reasignación hecha. ${
                              result.skipped.length === 1
                                ? "Una línea no se reservó"
                                : `${result.skipped.length} líneas no se reservaron`
                            }:`,
                            items: result.skipped.map((skip) => {
                              const product = productOf(skip.line_id)
                              return product ? `${product}: ${skip.message}` : skip.message
                            }),
                          }
                        : {
                            title: "Reasignación hecha. Revisá las cantidades reservadas.",
                            items: [],
                          }
                    )
                  },
                })
              }
            >
              <RefreshCcw aria-hidden="true" />
              Reasignar stock
            </Button>
          )}
          {canManage && unreserved && (
            <Button variant="outline" onClick={() => setClosingShort(true)}>
              <CircleSlash aria-hidden="true" />
              Cerrar faltantes
            </Button>
          )}
          {canManage && (
            <Button
              variant="outline"
              onClick={() =>
                setReason({
                  title: `¿Cancelar el pedido ${order.number}?`,
                  description:
                    open.length > 0
                      ? "El pedido tiene preparaciones abiertas: completalas o cancelalas antes de cancelar el pedido."
                      : "Se liberan las reservas de todo lo no preparado. Lo ya preparado queda en la ubicación de despacho, disponible.",
                  confirmLabel: "Cancelar pedido",
                  destructive: true,
                  onConfirm: (text) => cancel.mutateAsync({ id: order.id, reason: text ?? "" }),
                })
              }
            >
              <Ban aria-hidden="true" />
              Cancelar pedido
            </Button>
          )}
        </div>
      </div>

      {notice && (
        <Alert>
          <Info aria-hidden="true" />
          <AlertTitle>Stock reasignado</AlertTitle>
          <AlertDescription>
            <p>{notice.title}</p>
            {notice.items.length > 0 && (
              <ul aria-label="Líneas no reservadas" className="list-disc pl-5">
                {notice.items.map((item, index) => (
                  <li key={index}>{item}</li>
                ))}
              </ul>
            )}
          </AlertDescription>
        </Alert>
      )}
      {cancelled && order.cancelled_reason && (
        <Alert>
          <AlertTitle>Pedido cancelado</AlertTitle>
          <AlertDescription>{order.cancelled_reason}</AlertDescription>
        </Alert>
      )}

      <div className="grid gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Card className="gap-4">
          <CardHeader>
            <CardTitle className="text-base">Datos del pedido</CardTitle>
          </CardHeader>
          <CardContent>
            <DetailList
              items={[
                { label: "Cliente", value: order.customer_name },
                { label: "Tipo", value: ORDER_TYPE_LABELS[order.order_type] },
                { label: "Depósito", value: order.warehouse_code },
                { label: "Fecha requerida", value: formatPlainDate(order.required_date) },
                {
                  label: "Solicitud",
                  value: hasPermission("requests.read") ? (
                    <Link
                      to={`/solicitudes/${order.request_id}`}
                      className="font-mono hover:underline"
                    >
                      {order.request_number}
                    </Link>
                  ) : (
                    order.request_number
                  ),
                },
                {
                  label: order.order_type === "DISPATCH" ? "Destinatario" : "Retira",
                  value: order.destination?.recipient_name,
                },
                { label: "Dirección", value: destinationAddress(order.destination) },
                { label: "Contacto", value: destinationContact(order.destination) },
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
          <Table aria-label="Líneas del pedido">
            <TableHeader className="bg-muted/40">
              <TableRow className="hover:bg-transparent">
                <TableHead className="px-4">Producto</TableHead>
                <TableHead className="px-4 text-right">Pedido</TableHead>
                <TableHead className="px-4 text-right">Aprobado</TableHead>
                <TableHead className="px-4 text-right">Reservado</TableHead>
                <TableHead className="px-4 text-right">Preparado</TableHead>
                <TableHead className="px-4 text-right">Enviado</TableHead>
                <TableHead className="px-4 text-right">Devuelto</TableHead>
                <TableHead className="px-4 text-right">Faltante</TableHead>
                <TableHead className="px-4 text-right">Pendiente</TableHead>
                {canSeeReservations && <TableHead className="px-4">Reserva</TableHead>}
              </TableRow>
            </TableHeader>
            <TableBody>
              {order.lines.map((line) => {
                const missing = unreservedQuantity(line)
                return (
                  <TableRow key={line.id} data-testid={`order-line-${line.id}`}>
                    <TableCell className="px-4 py-3">
                      <div className="flex min-w-0 flex-col gap-0.5">
                        <span className="max-w-72 truncate">{line.product_name}</span>
                        <span className="font-mono text-xs text-muted-foreground">
                          {line.product_sku} · {TRACKING_LABELS[line.tracking_type]}
                          {line.lot_id && ` · lote ${line.lot_code ?? "pedido"}`}
                        </span>
                        {missing > 0 && !cancelled && (
                          <span className="text-xs text-amber-700 dark:text-amber-300">
                            Sin stock reservado: {formatQuantity(String(missing))}
                          </span>
                        )}
                      </div>
                    </TableCell>
                    <Qty value={line.requested_quantity} />
                    <Qty value={line.approved_quantity} />
                    <Qty value={line.reserved_quantity} />
                    <Qty value={line.picked_quantity} />
                    <Qty value={line.shipped_quantity} />
                    <Qty value={line.returned_quantity} />
                    <Qty value={line.short_quantity} />
                    <Qty value={line.pending_quantity} strong />
                    {canSeeReservations && (
                      <TableCell className="px-4 py-3">
                        {line.reservation_id ? (
                          <Link
                            to={`/reservas/${line.reservation_id}`}
                            className="text-sm hover:underline"
                          >
                            Ver reserva
                          </Link>
                        ) : (
                          <span className="text-sm text-muted-foreground">—</span>
                        )}
                      </TableCell>
                    )}
                  </TableRow>
                )
              })}
            </TableBody>
          </Table>
        </CardContent>
      </Card>

      <div className="grid gap-6 lg:grid-cols-2">
        {canSeePicking && (
          <Card className="gap-4">
            <CardHeader>
              <CardTitle className="text-base">Órdenes de preparación</CardTitle>
            </CardHeader>
            <CardContent className="px-0">
              {order.picking_orders.length === 0 ? (
                <EmptyState
                  icon={PackageOpen}
                  title="El pedido todavía no tiene órdenes de preparación."
                />
              ) : (
                <ul className="flex flex-col divide-y" aria-label="Órdenes de preparación">
                  {order.picking_orders.map((picking) => (
                    <li
                      key={picking.id}
                      className="flex items-center justify-between gap-3 px-4 py-3"
                    >
                      <Link
                        to={`/preparacion/${picking.id}`}
                        className="font-mono font-medium hover:underline"
                      >
                        {picking.number}
                      </Link>
                      <PickingStatusBadge status={picking.status as PickingStatus} />
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
        )}
        {canSeeShipments && (
          <Card className="gap-4">
            <CardHeader>
              <CardTitle className="text-base">Envíos</CardTitle>
            </CardHeader>
            <CardContent className="px-0">
              {order.shipments.length === 0 ? (
                <EmptyState icon={Truck} title="El pedido todavía no tiene envíos." />
              ) : (
                <ul className="flex flex-col divide-y" aria-label="Envíos del pedido">
                  {order.shipments.map((shipment) => (
                    <li
                      key={shipment.id}
                      className="flex items-center justify-between gap-3 px-4 py-3"
                    >
                      <div className="flex flex-col gap-0.5">
                        <Link
                          to={`/envios/${shipment.id}`}
                          className="font-mono font-medium hover:underline"
                        >
                          {shipment.number}
                        </Link>
                        <span className="font-mono text-xs text-muted-foreground">
                          {shipment.tracking_code}
                        </span>
                      </div>
                      <ShipmentStatusBadge status={shipment.status as ShipmentStatus} />
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
        )}
        {internal && (
          <Card className="gap-4">
            <CardHeader>
              <CardTitle className="text-base">Listo para despacho</CardTitle>
            </CardHeader>
            <CardContent>
              <DispatchReadinessPanel orderId={order.id} />
            </CardContent>
          </Card>
        )}
      </div>

      <Card className="gap-4">
        <CardHeader>
          <CardTitle className="text-base">Historial</CardTitle>
        </CardHeader>
        <CardContent>
          <OrderHistory orderId={order.id} />
        </CardContent>
      </Card>

      <ConfirmDialog request={confirm} onClose={() => setConfirm(null)} />
      <ReasonDialog request={reason} onClose={() => setReason(null)} />
      <CloseShortDialog order={order} open={closingShort} onOpenChange={setClosingShort} />
      <CreatePickingDialog order={order} open={creatingPicking} onOpenChange={setCreatingPicking} />
      <ShipmentFormDialog
        order={order}
        open={creatingShipment}
        onOpenChange={setCreatingShipment}
      />
    </div>
  )
}
