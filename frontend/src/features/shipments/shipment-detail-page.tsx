import {
  ArrowLeft,
  Ban,
  CheckCheck,
  ExternalLink,
  FilePen,
  MapPinPlus,
  Pencil,
  Undo2,
  RotateCcw as ReturnIcon,
} from "lucide-react"
import { useState } from "react"
import { Link, useParams } from "react-router"
import { TimelineButton } from "@/features/traceability/trace-links"
import { ReportIncidentButton } from "@/features/incidents/report-incident-button"

import { AuditCard } from "@/components/audit-info"
import { ConfirmDialog, type ConfirmRequest } from "@/components/confirm-dialog"
import { QueryError } from "@/components/data-states"
import { DetailList } from "@/components/detail-list"
import { ReasonDialog, type ReasonRequest } from "@/components/reason-dialog"
import { ShipmentStatusBadge } from "@/components/shipment-badges"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { useAuth } from "@/features/auth/auth-context"
import { useCustomerScope } from "@/features/customers/use-customers"
import { destinationAddress, destinationContact } from "@/features/requests/request-format"
import { DeliveryHistorySection } from "@/features/deliveries/delivery-history-section"
import { DELIVERY_HISTORY_STATUSES } from "@/features/deliveries/delivery-rules"
import { PackageFormDialog } from "@/features/shipments/package-form-dialog"
import { ReferenceDialog } from "@/features/shipments/reference-dialog"
import { ReturnDialog } from "@/features/shipments/return-dialog"
import { ShipmentFormDialog } from "@/features/shipments/shipment-form-dialog"
import { ShipmentPackages } from "@/features/shipments/shipment-packages"
import { safeTrackingUrl, shipmentActions } from "@/features/shipments/shipment-rules"
import { TrackingEventDialog } from "@/features/shipments/tracking-event-dialog"
import { TrackingTimeline } from "@/features/shipments/tracking-timeline"
import {
  useCancelShipment,
  useRemovePackage,
  useShipment,
  useShipmentAction,
} from "@/features/shipments/use-shipments"
import { formatDateTime } from "@/lib/format"
import { formatWeight } from "@/lib/shipment-labels"
import type { ShipmentPackage } from "@/types/shipments"

export function ShipmentDetailPage() {
  const { shipmentId = "" } = useParams()
  const { hasPermission } = useAuth()
  const scope = useCustomerScope()
  const { data: shipment, error, isPending, isError, isFetching, refetch } = useShipment(shipmentId)
  const action = useShipmentAction()
  const cancel = useCancelShipment()
  const removePackage = useRemovePackage(shipmentId)
  const [confirm, setConfirm] = useState<ConfirmRequest | null>(null)
  const [reason, setReason] = useState<ReasonRequest | null>(null)
  const [editing, setEditing] = useState(false)
  const [editingReference, setEditingReference] = useState(false)
  const [returning, setReturning] = useState(false)
  const [tracking, setTracking] = useState(false)
  const [packageDialog, setPackageDialog] = useState<
    { mode: "create" } | { mode: "edit"; pack: ShipmentPackage } | null
  >(null)

  const back = (
    <Button variant="ghost" size="sm" asChild className="w-fit">
      <Link to="/envios">
        <ArrowLeft aria-hidden="true" />
        Envíos
      </Link>
    </Button>
  )

  if (isPending) {
    return (
      <div className="flex flex-col gap-6">
        {back}
        <span role="status" className="sr-only">
          Cargando envío…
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
          title="No se pudo cargar el envío."
          error={error}
          onRetry={() => void refetch()}
          retrying={isFetching}
        />
      </div>
    )
  }

  const internal = !scope.isExternal
  const can = shipmentActions(shipment.status, {
    canManage: internal && hasPermission("shipments.manage"),
    canTrack: hasPermission("shipments.track"),
  })
  const trackingUrl = safeTrackingUrl(shipment.tracking_url)
  const canSeeOrder = hasPermission("orders.read")
  const canSeeDispatch = internal && hasPermission("shipments.read")
  const ready = shipment.packages.length > 0

  return (
    <div className="flex flex-col gap-6">
      {back}
      <div className="flex flex-col gap-3 lg:flex-row lg:items-end lg:justify-between">
        <div className="flex min-w-0 flex-col gap-1">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="font-mono text-2xl font-semibold tracking-tight">{shipment.number}</h1>
            <ShipmentStatusBadge status={shipment.status} />
          </div>
          <p className="text-sm text-muted-foreground">
            Seguimiento <span className="font-mono">{shipment.tracking_code}</span> ·{" "}
            {shipment.customer_name}
            {shipment.carrier_name && ` · ${shipment.carrier_name}`}
          </p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <TimelineButton kind="shipment" id={shipment.id} />
          <ReportIncidentButton
            type="SHIPMENT"
            id={shipment.id}
            number={shipment.number}
            customerId={shipment.customer_id}
          />
          {can.markReady && (
            <Button
              disabled={!ready}
              onClick={() =>
                setConfirm({
                  title: `¿Marcar ${shipment.number} como preparado?`,
                  description:
                    "El envío queda listo para incluirse en un despacho. Hace falta al menos un paquete con ítems, peso y transportista.",
                  confirmLabel: "Marcar preparado",
                  onConfirm: () => action.mutateAsync({ id: shipment.id, action: "mark-ready" }),
                })
              }
            >
              <CheckCheck aria-hidden="true" />
              Marcar listo
            </Button>
          )}
          {can.reopen && (
            <Button
              variant="outline"
              onClick={() =>
                setConfirm({
                  title: `¿Reabrir ${shipment.number}?`,
                  description: "Vuelve a pendiente de despacho y se pueden editar sus paquetes.",
                  confirmLabel: "Reabrir",
                  onConfirm: () => action.mutateAsync({ id: shipment.id, action: "reopen" }),
                })
              }
            >
              <Undo2 aria-hidden="true" />
              Reabrir
            </Button>
          )}
          {can.editPackages && (
            <Button variant="outline" onClick={() => setEditing(true)}>
              <Pencil aria-hidden="true" />
              Editar envío
            </Button>
          )}
          {can.editReference && (
            <Button variant="outline" onClick={() => setEditingReference(true)}>
              <FilePen aria-hidden="true" />
              Referencia externa
            </Button>
          )}
          {can.addEvent && (
            <Button variant="outline" onClick={() => setTracking(true)}>
              <MapPinPlus aria-hidden="true" />
              Registrar evento
            </Button>
          )}
          {can.return && (
            <Button variant="outline" onClick={() => setReturning(true)}>
              <ReturnIcon aria-hidden="true" />
              Devolver
            </Button>
          )}
          {can.cancel && (
            <Button
              variant="outline"
              onClick={() =>
                setReason({
                  title: `¿Cancelar ${shipment.number}?`,
                  description:
                    "Lo empacado sigue reservado para el pedido y se puede volver a enviar.",
                  confirmLabel: "Cancelar envío",
                  destructive: true,
                  onConfirm: (text) => cancel.mutateAsync({ id: shipment.id, reason: text ?? "" }),
                })
              }
            >
              <Ban aria-hidden="true" />
              Cancelar envío
            </Button>
          )}
        </div>
      </div>

      {shipment.status === "CANCELLED" && shipment.cancelled_reason && (
        <Alert>
          <AlertTitle>Envío cancelado</AlertTitle>
          <AlertDescription>{shipment.cancelled_reason}</AlertDescription>
        </Alert>
      )}
      {can.markReady && !ready && (
        <p className="text-sm text-muted-foreground">
          Agregá al menos un paquete para poder marcar el envío como listo.
        </p>
      )}

      <div className="grid gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Card className="gap-4">
          <CardHeader>
            <CardTitle className="text-base">Datos del envío</CardTitle>
          </CardHeader>
          <CardContent>
            <DetailList
              items={[
                {
                  label: "Pedido",
                  value: canSeeOrder ? (
                    <Link
                      to={`/pedidos/${shipment.order_id}`}
                      className="font-mono hover:underline"
                    >
                      {shipment.order_number}
                    </Link>
                  ) : (
                    <span className="font-mono">{shipment.order_number}</span>
                  ),
                },
                { label: "Cliente", value: shipment.customer_name },
                internal ? { label: "Depósito", value: shipment.warehouse_code } : null,
                { label: "Transportista", value: shipment.carrier_name },
                { label: "Servicio", value: shipment.carrier_service_name },
                {
                  label: "Referencia externa",
                  value: shipment.external_reference ? (
                    <span className="font-mono">{shipment.external_reference}</span>
                  ) : null,
                },
                {
                  label: "Despacho",
                  value:
                    shipment.dispatch_id && canSeeDispatch ? (
                      <Link
                        to={`/despachos/${shipment.dispatch_id}`}
                        className="font-mono hover:underline"
                      >
                        {shipment.dispatch_number}
                      </Link>
                    ) : (
                      shipment.dispatch_number
                    ),
                },
                { label: "Despachado", value: formatDateTime(shipment.dispatched_at, "") },
                { label: "Paquetes", value: String(shipment.packages_count) },
                { label: "Peso total", value: formatWeight(shipment.total_weight_kg) },
                {
                  label: "Enlace de seguimiento",
                  value: trackingUrl ? (
                    <a
                      href={trackingUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 hover:underline"
                    >
                      Ver en el transportista
                      <ExternalLink className="size-3.5" aria-hidden="true" />
                    </a>
                  ) : null,
                },
                { label: "Observaciones", value: shipment.notes, wide: true },
              ].filter((item) => item !== null)}
            />
          </CardContent>
        </Card>
        <AuditCard record={shipment} />
      </div>

      <Card className="gap-4">
        <CardHeader>
          <CardTitle className="text-base">Destino</CardTitle>
        </CardHeader>
        <CardContent>
          <DetailList
            items={[
              { label: "Destinatario", value: shipment.destination?.recipient_name },
              { label: "Dirección", value: destinationAddress(shipment.destination) },
              { label: "Contacto", value: destinationContact(shipment.destination) },
            ]}
          />
        </CardContent>
      </Card>

      <Card className="gap-4">
        <CardHeader>
          <CardTitle className="text-base">Paquetes</CardTitle>
        </CardHeader>
        <CardContent>
          <ShipmentPackages
            packages={shipment.packages}
            onAdd={can.editPackages ? () => setPackageDialog({ mode: "create" }) : undefined}
            onEdit={
              can.editPackages ? (pack) => setPackageDialog({ mode: "edit", pack }) : undefined
            }
            onRemove={
              can.editPackages
                ? (pack) =>
                    setConfirm({
                      title: `¿Quitar ${pack.number}?`,
                      description: "Sus ítems vuelven a estar disponibles para empacar.",
                      confirmLabel: "Quitar paquete",
                      destructive: true,
                      onConfirm: () => removePackage.mutateAsync(pack.id),
                    })
                : undefined
            }
          />
        </CardContent>
      </Card>

      <Card className="gap-4">
        <CardHeader>
          <CardTitle className="text-base">Seguimiento</CardTitle>
        </CardHeader>
        <CardContent>
          <TrackingTimeline shipmentId={shipment.id} />
        </CardContent>
      </Card>

      {DELIVERY_HISTORY_STATUSES.includes(shipment.status) && hasPermission("deliveries.read") && (
        <Card className="gap-4">
          <CardHeader>
            <CardTitle className="text-base">Entregas</CardTitle>
          </CardHeader>
          <CardContent>
            <DeliveryHistorySection shipmentId={shipment.id} />
          </CardContent>
        </Card>
      )}

      <ConfirmDialog request={confirm} onClose={() => setConfirm(null)} />
      <ReasonDialog request={reason} onClose={() => setReason(null)} />
      <ShipmentFormDialog shipment={shipment} open={editing} onOpenChange={setEditing} />
      <ReferenceDialog
        shipment={shipment}
        open={editingReference}
        onOpenChange={setEditingReference}
      />
      <ReturnDialog shipment={shipment} open={returning} onOpenChange={setReturning} />
      <TrackingEventDialog
        shipment={shipment}
        statuses={can.eventStatuses}
        open={tracking}
        onOpenChange={setTracking}
      />
      <PackageFormDialog
        shipment={shipment}
        pack={packageDialog?.mode === "edit" ? packageDialog.pack : undefined}
        open={packageDialog !== null}
        onOpenChange={(open) => !open && setPackageDialog(null)}
      />
    </div>
  )
}
