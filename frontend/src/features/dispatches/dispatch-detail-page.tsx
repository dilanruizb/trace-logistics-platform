import { ArrowLeft, Ban, CheckCheck, Plus, Printer, Trash2 } from "lucide-react"
import { useState } from "react"
import { Link, useParams } from "react-router"

import { AuditCard } from "@/components/audit-info"
import { ConfirmDialog, type ConfirmRequest } from "@/components/confirm-dialog"
import { EmptyState, QueryError } from "@/components/data-states"
import { DetailList } from "@/components/detail-list"
import { ReasonDialog, type ReasonRequest } from "@/components/reason-dialog"
import { DispatchStatusBadge, ShipmentStatusBadge } from "@/components/shipment-badges"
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
import { AddShipmentsDialog } from "@/features/dispatches/add-shipments-dialog"
import { ConfirmDispatchDialog } from "@/features/dispatches/confirm-dispatch-dialog"
import { DispatchDocuments } from "@/features/dispatches/dispatch-documents"
import {
  useCancelDispatch,
  useDispatch,
  useRemoveDispatchShipment,
} from "@/features/dispatches/use-dispatches"
import { formatDateTime } from "@/lib/format"
import { formatWeight } from "@/lib/shipment-labels"

export function DispatchDetailPage() {
  const { dispatchId = "" } = useParams()
  const { hasPermission } = useAuth()
  const { data: dispatch, error, isPending, isError, isFetching, refetch } = useDispatch(dispatchId)
  const cancel = useCancelDispatch()
  const removeShipment = useRemoveDispatchShipment(dispatchId)
  const [confirm, setConfirm] = useState<ConfirmRequest | null>(null)
  const [reason, setReason] = useState<ReasonRequest | null>(null)
  const [confirming, setConfirming] = useState(false)
  const [adding, setAdding] = useState(false)

  const back = (
    <Button variant="ghost" size="sm" asChild className="w-fit">
      <Link to="/despachos">
        <ArrowLeft aria-hidden="true" />
        Despachos
      </Link>
    </Button>
  )

  if (isPending) {
    return (
      <div className="flex flex-col gap-6">
        {back}
        <span role="status" className="sr-only">
          Cargando despacho…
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
          title="No se pudo cargar el despacho."
          error={error}
          onRetry={() => void refetch()}
          retrying={isFetching}
        />
      </div>
    )
  }

  const open = dispatch.status === "OPEN"
  const canManage = hasPermission("shipments.manage")
  const canManageOpen = canManage && open

  return (
    <div className="flex flex-col gap-6">
      {back}
      <div className="flex flex-col gap-3 lg:flex-row lg:items-end lg:justify-between">
        <div className="flex min-w-0 flex-col gap-1">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="font-mono text-2xl font-semibold tracking-tight">{dispatch.number}</h1>
            <DispatchStatusBadge status={dispatch.status} />
          </div>
          <p className="text-sm text-muted-foreground">
            {dispatch.carrier_name} · Depósito {dispatch.warehouse_code}
          </p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <Button variant="outline" asChild>
            <Link to={`/despachos/${dispatch.id}/manifiesto`}>
              <Printer aria-hidden="true" />
              Manifiesto
            </Link>
          </Button>
          {canManageOpen && (
            <Button disabled={dispatch.shipments.length === 0} onClick={() => setConfirming(true)}>
              <CheckCheck aria-hidden="true" />
              Confirmar despacho
            </Button>
          )}
          {canManageOpen && (
            <Button
              variant="outline"
              onClick={() =>
                setReason({
                  title: `¿Cancelar ${dispatch.number}?`,
                  description: "Sus envíos quedan preparados y se pueden incluir en otro despacho.",
                  confirmLabel: "Cancelar despacho",
                  destructive: true,
                  onConfirm: (text) => cancel.mutateAsync({ id: dispatch.id, reason: text ?? "" }),
                })
              }
            >
              <Ban aria-hidden="true" />
              Cancelar despacho
            </Button>
          )}
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Card className="gap-4">
          <CardHeader>
            <CardTitle className="text-base">Datos del despacho</CardTitle>
          </CardHeader>
          <CardContent>
            <DetailList
              items={[
                { label: "Transportista", value: dispatch.carrier_name },
                { label: "Depósito", value: dispatch.warehouse_code },
                { label: "Salida programada", value: formatDateTime(dispatch.scheduled_at, "") },
                { label: "Despachado", value: formatDateTime(dispatch.dispatched_at, "") },
                { label: "Responsable", value: dispatch.responsible?.full_name },
                { label: "Patente", value: dispatch.vehicle_plate },
                { label: "Conductor", value: dispatch.driver_name },
                { label: "Total de paquetes", value: String(dispatch.total_packages) },
                { label: "Peso total", value: formatWeight(dispatch.total_weight_kg) },
                { label: "Observaciones", value: dispatch.notes, wide: true },
              ]}
            />
          </CardContent>
        </Card>
        <AuditCard record={dispatch} />
      </div>

      <Card className="gap-4">
        <CardHeader className="flex flex-row items-center justify-between">
          <CardTitle className="text-base">Envíos</CardTitle>
          {canManageOpen && (
            <Button variant="outline" size="sm" onClick={() => setAdding(true)}>
              <Plus aria-hidden="true" />
              Agregar envíos
            </Button>
          )}
        </CardHeader>
        <CardContent className="px-0">
          {dispatch.shipments.length === 0 ? (
            <EmptyState title="El despacho todavía no tiene envíos." />
          ) : (
            <Table aria-label="Envíos del despacho">
              <TableHeader className="bg-muted/40">
                <TableRow className="hover:bg-transparent">
                  <TableHead className="px-4">Envío</TableHead>
                  <TableHead className="hidden px-4 md:table-cell">Cliente</TableHead>
                  <TableHead className="hidden px-4 text-right sm:table-cell">Paquetes</TableHead>
                  <TableHead className="hidden px-4 text-right sm:table-cell">Peso</TableHead>
                  <TableHead className="px-4">Estado</TableHead>
                  {canManageOpen && (
                    <TableHead className="px-4">
                      <span className="sr-only">Acciones</span>
                    </TableHead>
                  )}
                </TableRow>
              </TableHeader>
              <TableBody>
                {dispatch.shipments.map((shipment) => (
                  <TableRow key={shipment.id}>
                    <TableCell className="px-4 py-3">
                      <div className="flex flex-col gap-0.5">
                        <Link
                          to={`/envios/${shipment.id}`}
                          className="font-mono font-medium hover:underline"
                        >
                          {shipment.number}
                        </Link>
                        <span className="text-xs text-muted-foreground">
                          Pedido {shipment.order_number}
                        </span>
                      </div>
                    </TableCell>
                    <TableCell className="hidden max-w-48 truncate px-4 py-3 md:table-cell">
                      {shipment.customer_name}
                    </TableCell>
                    <TableCell className="hidden px-4 py-3 text-right tabular-nums sm:table-cell">
                      {shipment.packages_count}
                    </TableCell>
                    <TableCell className="hidden px-4 py-3 text-right tabular-nums sm:table-cell">
                      {formatWeight(shipment.total_weight_kg)}
                    </TableCell>
                    <TableCell className="px-4 py-3">
                      <ShipmentStatusBadge status={shipment.status} />
                    </TableCell>
                    {canManageOpen && (
                      <TableCell className="px-4 py-3 text-right">
                        <Button
                          variant="outline"
                          size="sm"
                          aria-label={`Quitar ${shipment.number}`}
                          onClick={() =>
                            setConfirm({
                              title: `¿Quitar ${shipment.number} del despacho?`,
                              description: "El envío sigue preparado y se puede despachar después.",
                              confirmLabel: "Quitar envío",
                              destructive: true,
                              onConfirm: () => removeShipment.mutateAsync(shipment.id),
                            })
                          }
                        >
                          <Trash2 aria-hidden="true" />
                          Quitar
                        </Button>
                      </TableCell>
                    )}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      <Card className="gap-4">
        <CardHeader>
          <CardTitle className="text-base">Documentos</CardTitle>
        </CardHeader>
        <CardContent>
          <DispatchDocuments dispatch={dispatch} canUpload={canManage} />
        </CardContent>
      </Card>

      {dispatch.status === "CONFIRMED" && (
        <Alert>
          <AlertTitle>Despacho confirmado</AlertTitle>
          <AlertDescription>
            La mercadería salió del depósito. El seguimiento de cada envío continúa en su detalle.
          </AlertDescription>
        </Alert>
      )}

      <ConfirmDialog request={confirm} onClose={() => setConfirm(null)} />
      <ReasonDialog request={reason} onClose={() => setReason(null)} />
      <ConfirmDispatchDialog dispatch={dispatch} open={confirming} onOpenChange={setConfirming} />
      <AddShipmentsDialog dispatch={dispatch} open={adding} onOpenChange={setAdding} />
    </div>
  )
}
