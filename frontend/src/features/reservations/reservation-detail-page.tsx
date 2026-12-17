import { ArrowLeft, Info, PackageMinus, Unlock } from "lucide-react"
import { useState } from "react"
import { Link, useParams } from "react-router"

import { AuditCard } from "@/components/audit-info"
import { QueryError } from "@/components/data-states"
import { DetailList } from "@/components/detail-list"
import { ReservationStatusBadge } from "@/components/inventory-badges"
import { ReasonDialog, type ReasonRequest } from "@/components/reason-dialog"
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
import { isOrderManaged } from "@/features/reservations/reservation-schema"
import { useReservation, useReservationAction } from "@/features/reservations/use-reservations"
import { formatDateTime } from "@/lib/format"
import { formatQuantity } from "@/lib/quantity"

export function ReservationDetailPage() {
  const { reservationId = "" } = useParams()
  const { hasPermission } = useAuth()
  const scope = useCustomerScope()
  const {
    data: reservation,
    error,
    isPending,
    isError,
    isFetching,
    refetch,
  } = useReservation(reservationId)
  const action = useReservationAction()
  const [reason, setReason] = useState<ReasonRequest | null>(null)

  const back = (
    <Button variant="ghost" size="sm" asChild className="w-fit">
      <Link to="/reservas">
        <ArrowLeft aria-hidden="true" />
        Reservas
      </Link>
    </Button>
  )

  if (isPending) {
    return (
      <div className="flex flex-col gap-6">
        {back}
        <span role="status" className="sr-only">
          Cargando reserva…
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
          title="No se pudo cargar la reserva."
          error={error}
          onRetry={() => void refetch()}
          retrying={isFetching}
        />
      </div>
    )
  }

  // Las reservas de pedidos las gestiona el pedido (el backend responde
  // `409 reservation_managed_by_order` si se intenta liberarlas o consumirlas desde acá).
  const managedByOrder = isOrderManaged(reservation)
  const canOperate =
    !scope.isExternal &&
    hasPermission("inventory.reserve") &&
    reservation.status === "ACTIVE" &&
    !managedByOrder

  return (
    <div className="flex flex-col gap-6">
      {back}
      <div className="flex flex-col gap-3 lg:flex-row lg:items-end lg:justify-between">
        <div className="flex min-w-0 flex-col gap-1">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="font-mono text-2xl font-semibold tracking-tight">
              {reservation.number}
            </h1>
            <ReservationStatusBadge status={reservation.status} />
          </div>
          <p className="text-sm text-muted-foreground">
            {reservation.customer_name} · {reservation.product_sku} · Depósito{" "}
            {reservation.warehouse_code}
          </p>
        </div>
        {canOperate && (
          <div className="flex shrink-0 flex-wrap items-center gap-2">
            <Button
              variant="outline"
              onClick={() =>
                setReason({
                  title: `¿Liberar la reserva ${reservation.number}?`,
                  description: "La existencia reservada vuelve a estar disponible.",
                  confirmLabel: "Liberar",
                  required: false,
                  onConfirm: (text) =>
                    action.mutateAsync({ id: reservation.id, action: "release", reason: text }),
                })
              }
            >
              <Unlock aria-hidden="true" />
              Liberar
            </Button>
            <Button
              onClick={() =>
                setReason({
                  title: `¿Consumir la reserva ${reservation.number}?`,
                  description:
                    "Se registra el egreso de la existencia reservada. Esta acción no se puede deshacer desde la reserva.",
                  confirmLabel: "Consumir",
                  destructive: true,
                  required: false,
                  onConfirm: (text) =>
                    action.mutateAsync({ id: reservation.id, action: "consume", reason: text }),
                })
              }
            >
              <PackageMinus aria-hidden="true" />
              Consumir
            </Button>
          </div>
        )}
      </div>

      {managedByOrder && reservation.status === "ACTIVE" && (
        <Alert>
          <Info aria-hidden="true" />
          <AlertTitle>Reserva gestionada por un pedido</AlertTitle>
          <AlertDescription>
            Esta reserva pertenece a una línea de pedido: se libera o se consume desde el pedido
            (cancelándolo, cerrando faltantes o preparándolo), no desde acá.
          </AlertDescription>
        </Alert>
      )}

      <div className="grid gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Card className="gap-4">
          <CardHeader>
            <CardTitle className="text-base">Datos de la reserva</CardTitle>
          </CardHeader>
          <CardContent>
            <DetailList
              items={[
                {
                  label: "Producto",
                  value: (
                    <>
                      <span className="font-mono">{reservation.product_sku}</span> ·{" "}
                      {reservation.product_name}
                    </>
                  ),
                  wide: true,
                },
                { label: "Cliente", value: reservation.customer_name },
                { label: "Depósito", value: reservation.warehouse_code },
                { label: "Cantidad", value: formatQuantity(reservation.quantity) },
                { label: "Lote pedido", value: reservation.lot_code },
                {
                  label: "Referencia",
                  value: (
                    <span className="font-mono">
                      {reservation.reference_type} · {reservation.reference_id}
                    </span>
                  ),
                },
                {
                  label: "Pedido",
                  value:
                    reservation.order_id && reservation.order_number ? (
                      hasPermission("orders.read") ? (
                        <Link
                          to={`/pedidos/${reservation.order_id}`}
                          className="font-mono hover:underline"
                        >
                          {reservation.order_number}
                        </Link>
                      ) : (
                        <span className="font-mono">{reservation.order_number}</span>
                      )
                    ) : null,
                },
                {
                  label: "Liberada",
                  value: reservation.released_at ? formatDateTime(reservation.released_at) : null,
                },
                {
                  label: "Consumida",
                  value: reservation.consumed_at ? formatDateTime(reservation.consumed_at) : null,
                },
                { label: "Observaciones", value: reservation.notes, wide: true },
              ]}
            />
          </CardContent>
        </Card>
        <AuditCard record={reservation} />
      </div>

      <Card className="gap-4">
        <CardHeader>
          <CardTitle className="text-base">Asignaciones</CardTitle>
        </CardHeader>
        <CardContent className="px-0">
          {reservation.allocations.length === 0 ? (
            <p className="px-6 text-sm text-muted-foreground">La reserva no tiene asignaciones.</p>
          ) : (
            <Table aria-label="Asignaciones">
              <TableHeader className="bg-muted/40">
                <TableRow className="hover:bg-transparent">
                  <TableHead className="px-4">Ubicación</TableHead>
                  <TableHead className="px-4">Lote / serie</TableHead>
                  <TableHead className="px-4 text-right">Cantidad</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {reservation.allocations.map((allocation) => (
                  <TableRow key={allocation.balance_id}>
                    <TableCell className="px-4 py-3 font-mono text-sm">
                      {allocation.location_code}
                    </TableCell>
                    <TableCell className="px-4 py-3 font-mono text-sm">
                      {allocation.lot_code ?? allocation.serial_number ?? "—"}
                    </TableCell>
                    <TableCell className="px-4 py-3 text-right tabular-nums">
                      {formatQuantity(allocation.quantity)}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>
      <ReasonDialog request={reason} onClose={() => setReason(null)} />
    </div>
  )
}
