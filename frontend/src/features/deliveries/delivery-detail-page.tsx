import { ArrowLeft, CalendarClock, CircleCheck, RotateCcw } from "lucide-react"
import { useState } from "react"
import { Link, useParams } from "react-router"

import { QueryError } from "@/components/data-states"
import { DeliveryStatusBadge } from "@/components/delivery-badges"
import { DetailList } from "@/components/detail-list"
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
import { AttemptsList } from "@/features/deliveries/attempts-list"
import { deliveryActions, totalDelivered, totalPending } from "@/features/deliveries/delivery-rules"
import { RecordAttemptForm } from "@/features/deliveries/record-attempt-form"
import { RescheduleDialog } from "@/features/deliveries/reschedule-dialog"
import { useDelivery } from "@/features/deliveries/use-deliveries"
import { destinationAddress, destinationContact } from "@/features/requests/request-format"
import { ReturnDialog } from "@/features/shipments/return-dialog"
import { shipmentActions } from "@/features/shipments/shipment-rules"
import { useShipment } from "@/features/shipments/use-shipments"
import { formatDate } from "@/lib/format"
import { formatQuantity } from "@/lib/quantity"
import type { DeliveryAttempt } from "@/types/deliveries"

/** `/entregas/:shipmentId`: ítems entregados/pendientes, historial y registro del resultado. */
export function DeliveryDetailPage() {
  const { shipmentId = "" } = useParams()
  const { user, hasPermission } = useAuth()
  const { data: delivery, error, isPending, isError, isFetching, refetch } = useDelivery(shipmentId)
  // El envío completo aporta destino y depósito (devolución); si falla, la pantalla sigue.
  const shipmentQuery = useShipment(shipmentId)
  const shipment = shipmentQuery.data
  const [rescheduling, setRescheduling] = useState(false)
  const [returning, setReturning] = useState(false)
  const [formKey, setFormKey] = useState(0)
  const [notice, setNotice] = useState<DeliveryAttempt | null>(null)

  const back = (
    <Button variant="ghost" size="sm" asChild className="w-fit">
      <Link to="/entregas">
        <ArrowLeft aria-hidden="true" />
        Entregas
      </Link>
    </Button>
  )

  if (isPending) {
    return (
      <div className="flex flex-col gap-6">
        {back}
        <span role="status" className="sr-only">
          Cargando entrega…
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
          title="No se pudo cargar la entrega."
          error={error}
          onRetry={() => void refetch()}
          retrying={isFetching}
        />
      </div>
    )
  }

  const isCustomerUser = Boolean(user?.customer)
  const internal = user?.user_type === "internal"
  const actions = deliveryActions(delivery, {
    canRecord: hasPermission("deliveries.record"),
    isCustomerUser,
  })
  const pending = totalPending(delivery.items)
  const delivered = totalDelivered(delivery.items)
  const canReturn =
    internal &&
    pending > 0 &&
    shipmentActions(delivery.shipment.status, {
      canManage: hasPermission("shipments.manage"),
      canTrack: false,
    }).return
  const canVoid = internal && hasPermission("deliveries.manage")
  const showShipmentLink = hasPermission("shipments.read")

  return (
    <div className="flex flex-col gap-6">
      {back}
      <div className="flex flex-col gap-3 lg:flex-row lg:items-end lg:justify-between">
        <div className="flex min-w-0 flex-col gap-1">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="font-mono text-2xl font-semibold tracking-tight">
              {delivery.shipment.number}
            </h1>
            <DeliveryStatusBadge
              status={delivery.shipment.status}
              deliveredQuantity={String(delivered)}
            />
          </div>
          <p className="text-sm text-muted-foreground">
            Seguimiento <span className="font-mono">{delivery.shipment.tracking_code}</span>
            {showShipmentLink && (
              <>
                {" · "}
                <Link to={`/envios/${delivery.shipment.id}`} className="hover:underline">
                  Ver envío
                </Link>
              </>
            )}
          </p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          {actions.reschedule && (
            <Button variant="outline" onClick={() => setRescheduling(true)}>
              <CalendarClock aria-hidden="true" />
              Reprogramar
            </Button>
          )}
          {canReturn && shipment && (
            <Button variant="outline" onClick={() => setReturning(true)}>
              <RotateCcw aria-hidden="true" />
              Devolver lo pendiente
            </Button>
          )}
        </div>
      </div>

      {notice && (
        <Alert>
          <CircleCheck aria-hidden="true" />
          <AlertTitle>Resultado registrado</AlertTitle>
          <AlertDescription>
            Se registró el intento {notice.attempt_number} ({notice.number}).
          </AlertDescription>
        </Alert>
      )}
      {delivery.shipment.status === "FAILED_DELIVERY" &&
        delivery.attempts_used >= delivery.max_attempts &&
        pending > 0 && (
          <Alert variant="destructive">
            <AlertTitle>Máximo de intentos alcanzado</AlertTitle>
            <AlertDescription>
              Ya no se puede reprogramar: solo queda devolver lo pendiente.
            </AlertDescription>
          </Alert>
        )}

      <Card className="gap-4">
        <CardHeader>
          <CardTitle className="text-base">Resumen</CardTitle>
        </CardHeader>
        <CardContent>
          <DetailList
            items={[
              {
                label: "Intentos",
                value: `${delivery.attempts_used} de ${delivery.max_attempts}`,
              },
              { label: "Entrega programada", value: formatDate(delivery.scheduled_for, "") },
              { label: "Entregado", value: formatQuantity(String(delivered)) },
              { label: "Pendiente", value: formatQuantity(String(pending)) },
              { label: "Destinatario", value: shipment?.destination?.recipient_name },
              {
                label: "Dirección",
                value: shipment ? destinationAddress(shipment.destination) : null,
              },
              {
                label: "Contacto",
                value: shipment ? destinationContact(shipment.destination) : null,
              },
            ]}
          />
        </CardContent>
      </Card>

      <Card className="gap-4">
        <CardHeader>
          <CardTitle className="text-base">Ítems</CardTitle>
        </CardHeader>
        <CardContent className="px-0">
          <Table aria-label="Ítems de la entrega">
            <TableHeader className="bg-muted/40">
              <TableRow className="hover:bg-transparent">
                <TableHead className="px-4">Producto</TableHead>
                <TableHead className="hidden px-4 sm:table-cell">Paquete</TableHead>
                <TableHead className="px-4 text-right">Cantidad</TableHead>
                <TableHead className="px-4 text-right">Entregado</TableHead>
                <TableHead className="hidden px-4 text-right sm:table-cell">Devuelto</TableHead>
                <TableHead className="px-4 text-right">Pendiente</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {delivery.items.map((item) => (
                <TableRow key={item.id}>
                  <TableCell className="px-4 py-3">
                    <div className="flex flex-col gap-0.5">
                      <span className="font-mono text-sm font-medium">{item.product_sku}</span>
                      <span className="text-xs text-muted-foreground">{item.product_name}</span>
                      {(item.lot_code || item.serial_number) && (
                        <span className="text-xs text-muted-foreground">
                          {item.lot_code && `Lote ${item.lot_code}`}
                          {item.serial_number && `Serie ${item.serial_number}`}
                        </span>
                      )}
                    </div>
                  </TableCell>
                  <TableCell className="hidden px-4 py-3 font-mono text-sm sm:table-cell">
                    {item.package_number}
                  </TableCell>
                  <TableCell className="px-4 py-3 text-right tabular-nums">
                    {formatQuantity(item.quantity)}
                  </TableCell>
                  <TableCell className="px-4 py-3 text-right tabular-nums">
                    {formatQuantity(item.delivered_quantity)}
                  </TableCell>
                  <TableCell className="hidden px-4 py-3 text-right tabular-nums sm:table-cell">
                    {formatQuantity(item.returned_quantity)}
                  </TableCell>
                  <TableCell className="px-4 py-3 text-right font-medium tabular-nums">
                    {formatQuantity(item.pending_quantity)}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>

      {actions.record && (
        <Card className="gap-4">
          <CardHeader>
            <CardTitle className="text-base">Registrar resultado</CardTitle>
          </CardHeader>
          <CardContent>
            <RecordAttemptForm
              key={formKey}
              shipmentId={shipmentId}
              delivery={delivery}
              onRecorded={(attempt) => {
                setNotice(attempt)
                setFormKey((current) => current + 1)
              }}
            />
          </CardContent>
        </Card>
      )}

      <Card className="gap-4">
        <CardHeader>
          <CardTitle className="text-base">Historial de intentos</CardTitle>
        </CardHeader>
        <CardContent>
          <AttemptsList attempts={delivery.attempts} canVoid={canVoid} />
        </CardContent>
      </Card>

      <RescheduleDialog
        shipmentId={shipmentId}
        shipmentNumber={delivery.shipment.number}
        open={rescheduling}
        onOpenChange={setRescheduling}
      />
      {shipment && (
        <ReturnDialog shipment={shipment} open={returning} onOpenChange={setReturning} />
      )}
    </div>
  )
}
