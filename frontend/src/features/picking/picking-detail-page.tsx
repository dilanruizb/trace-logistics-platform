import { ArrowLeft, Ban, CheckCheck, MapPin, Play, UserRoundCog } from "lucide-react"
import { useState } from "react"
import { Link, useParams } from "react-router"

import { ConfirmDialog, type ConfirmRequest } from "@/components/confirm-dialog"
import { QueryError } from "@/components/data-states"
import { DetailList } from "@/components/detail-list"
import { PickingLineStatusBadge, PickingStatusBadge } from "@/components/order-badges"
import { ReasonDialog, type ReasonRequest } from "@/components/reason-dialog"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { useAuth } from "@/features/auth/auth-context"
import { AssignPickingDialog } from "@/features/picking/assign-picking-dialog"
import { ConfirmPickDialog } from "@/features/picking/confirm-pick-dialog"
import { useCancelPicking, usePickingAction, usePickingOrder } from "@/features/picking/use-picking"
import { formatPlainDate, UNIT_LABELS } from "@/lib/catalog-labels"
import { formatDateTime } from "@/lib/format"
import { DIFFERENCE_REASON_LABELS } from "@/lib/order-labels"
import { formatQuantity, isPositive } from "@/lib/quantity"
import { cn } from "@/lib/utils"
import type { PickingLine } from "@/types/picking"

function LineCard({
  line,
  canConfirm,
  onConfirm,
}: {
  line: PickingLine
  canConfirm: boolean
  onConfirm: () => void
}) {
  const pending = line.status === "PENDING"
  return (
    <li
      aria-label={`Línea ${line.sequence}`}
      className={cn(
        "flex flex-col gap-3 rounded-lg border p-4 sm:flex-row sm:items-center sm:justify-between",
        !pending && "bg-muted/30"
      )}
    >
      <div className="flex min-w-0 flex-col gap-1">
        <div className="flex items-center gap-2">
          <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-muted text-xs font-medium tabular-nums">
            {line.sequence}
          </span>
          <PickingLineStatusBadge status={line.status} />
        </div>
        <p className="flex items-center gap-2 font-mono text-xl font-semibold break-all">
          <MapPin className="size-5 shrink-0 text-muted-foreground" aria-hidden="true" />
          {line.from_location_code}
        </p>
        <p className="text-sm">
          <span className="font-mono">{line.product_sku}</span> — {line.product_name}
        </p>
        {(line.lot_code || line.serial_number) && (
          <p className="font-mono text-xs text-muted-foreground">
            {line.lot_code && `Lote ${line.lot_code}`}
            {line.lot_expires_on && ` (vence ${formatPlainDate(line.lot_expires_on)})`}
            {line.lot_code && line.serial_number && " · "}
            {line.serial_number && `Serie ${line.serial_number}`}
          </p>
        )}
        {!pending && (
          <p className="text-xs text-muted-foreground">
            Recogido {formatQuantity(line.picked_quantity)}
            {isPositive(line.short_quantity) &&
              ` · faltante ${formatQuantity(line.short_quantity)}`}
            {line.difference_reason && ` · ${DIFFERENCE_REASON_LABELS[line.difference_reason]}`}
            {line.picked_by && ` · ${line.picked_by.full_name}`}
            {line.picked_at && `, ${formatDateTime(line.picked_at)}`}
          </p>
        )}
        {line.difference_notes && <p className="text-xs">{line.difference_notes}</p>}
      </div>
      <div className="flex items-center justify-between gap-4 sm:flex-col sm:items-end">
        <div className="text-right">
          <p className="text-xs text-muted-foreground">A recoger</p>
          <p className="text-2xl font-semibold tabular-nums">
            {formatQuantity(line.quantity_to_pick)}
          </p>
          <p className="text-xs text-muted-foreground">{UNIT_LABELS[line.unit_of_measure]}</p>
        </div>
        {pending && canConfirm && (
          <Button
            className="h-11 min-w-28"
            onClick={onConfirm}
            aria-label={`Confirmar línea ${line.sequence}`}
          >
            Confirmar
          </Button>
        )}
      </div>
    </li>
  )
}

export function PickingDetailPage() {
  const { pickingId = "" } = useParams()
  const { user, hasPermission } = useAuth()
  const {
    data: picking,
    error,
    isPending,
    isError,
    isFetching,
    refetch,
  } = usePickingOrder(pickingId)
  const action = usePickingAction()
  const cancel = useCancelPicking()
  const [confirm, setConfirm] = useState<ConfirmRequest | null>(null)
  const [reason, setReason] = useState<ReasonRequest | null>(null)
  const [assigning, setAssigning] = useState(false)
  const [confirmingLine, setConfirmingLine] = useState<PickingLine | null>(null)

  const back = (
    <Button variant="ghost" size="sm" asChild className="w-fit">
      <Link to="/preparacion">
        <ArrowLeft aria-hidden="true" />
        Preparación
      </Link>
    </Button>
  )

  if (isPending) {
    return (
      <div className="flex flex-col gap-6">
        {back}
        <span role="status" className="sr-only">
          Cargando orden de preparación…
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
          title="No se pudo cargar la orden de preparación."
          error={error}
          onRetry={() => void refetch()}
          retrying={isFetching}
        />
      </div>
    )
  }

  const canExecute = hasPermission("picking.execute")
  const canManage = hasPermission("picking.manage")
  const open = picking.status === "PENDING" || picking.status === "IN_PROGRESS"
  const assignedToOther =
    picking.assigned_to !== null && picking.assigned_to.id !== user?.id && !canManage
  const lines = [...picking.lines].sort((a, b) => a.sequence - b.sequence)
  const active = lines.filter((line) => line.status !== "CANCELLED")
  const confirmed = active.filter((line) => line.status !== "PENDING").length
  const allConfirmed = confirmed === active.length
  const inProgress = picking.status === "IN_PROGRESS"

  return (
    <div className="flex flex-col gap-6">
      {back}
      <div className="flex flex-col gap-3 lg:flex-row lg:items-end lg:justify-between">
        <div className="flex min-w-0 flex-col gap-1">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="font-mono text-2xl font-semibold tracking-tight">{picking.number}</h1>
            <PickingStatusBadge status={picking.status} />
          </div>
          <p className="text-sm text-muted-foreground">
            Pedido{" "}
            {hasPermission("orders.read") ? (
              <Link to={`/pedidos/${picking.order_id}`} className="font-mono hover:underline">
                {picking.order_number}
              </Link>
            ) : (
              <span className="font-mono">{picking.order_number}</span>
            )}{" "}
            · {picking.customer_name} · Depósito {picking.warehouse_code}
          </p>
        </div>
        <div className="grid grid-cols-1 gap-2 sm:flex sm:flex-wrap sm:items-center">
          {canExecute && picking.status === "PENDING" && (
            <Button
              className="h-11 sm:h-9"
              disabled={assignedToOther}
              onClick={() =>
                setConfirm({
                  title: `¿Iniciar ${picking.number}?`,
                  description: "La preparación queda en curso y podés confirmar sus líneas.",
                  confirmLabel: "Iniciar",
                  onConfirm: () => action.mutateAsync({ id: picking.id, action: "start" }),
                })
              }
            >
              <Play aria-hidden="true" />
              Iniciar preparación
            </Button>
          )}
          {canExecute && inProgress && (
            <Button
              className="h-11 sm:h-9"
              disabled={!allConfirmed}
              onClick={() =>
                setConfirm({
                  title: `¿Completar ${picking.number}?`,
                  description: "La preparación queda completada y no admite más cambios.",
                  confirmLabel: "Completar",
                  onConfirm: () => action.mutateAsync({ id: picking.id, action: "complete" }),
                })
              }
            >
              <CheckCheck aria-hidden="true" />
              Completar
            </Button>
          )}
          {canManage && hasPermission("users.read") && open && (
            <Button variant="outline" className="h-11 sm:h-9" onClick={() => setAssigning(true)}>
              <UserRoundCog aria-hidden="true" />
              {picking.assigned_to ? "Reasignar" : "Asignar"}
            </Button>
          )}
          {canManage && open && (
            <Button
              variant="outline"
              className="h-11 sm:h-9"
              onClick={() =>
                setReason({
                  title: `¿Cancelar ${picking.number}?`,
                  description:
                    "Las líneas pendientes quedan canceladas y su mercadería sigue reservada en su ubicación (se puede volver a preparar). Lo ya recogido queda en despacho.",
                  confirmLabel: "Cancelar preparación",
                  destructive: true,
                  onConfirm: (text) => cancel.mutateAsync({ id: picking.id, reason: text ?? "" }),
                })
              }
            >
              <Ban aria-hidden="true" />
              Cancelar
            </Button>
          )}
        </div>
      </div>

      {assignedToOther && picking.status === "PENDING" && (
        <Alert>
          <AlertTitle>Asignada a {picking.assigned_to?.full_name}</AlertTitle>
          <AlertDescription>
            Solo esa persona o un supervisor pueden iniciar esta preparación.
          </AlertDescription>
        </Alert>
      )}
      {canExecute && inProgress && !allConfirmed && (
        <p className="text-sm text-muted-foreground">
          Confirmá todas las líneas para completar la preparación.
        </p>
      )}
      {picking.status === "CANCELLED" && picking.cancelled_reason && (
        <Alert>
          <AlertTitle>Preparación cancelada</AlertTitle>
          <AlertDescription>{picking.cancelled_reason}</AlertDescription>
        </Alert>
      )}

      <Card className="gap-4">
        <CardHeader>
          <CardTitle className="text-base">Datos de la preparación</CardTitle>
        </CardHeader>
        <CardContent>
          <DetailList
            items={[
              {
                label: "Ubicación de despacho",
                value: <span className="font-mono">{picking.staging_location_code}</span>,
              },
              { label: "Asignada a", value: picking.assigned_to?.full_name ?? "Sin asignar" },
              { label: "Iniciada", value: formatDateTime(picking.started_at) },
              { label: "Completada", value: formatDateTime(picking.completed_at) },
              {
                label: "Avance",
                value: `${confirmed} de ${active.length} líneas confirmadas`,
              },
            ]}
          />
        </CardContent>
      </Card>

      <section aria-labelledby="picking-lines-title" className="flex flex-col gap-3">
        <h2 id="picking-lines-title" className="text-base font-semibold">
          Recorrido
        </h2>
        <ol className="flex flex-col gap-3" aria-label="Líneas a recoger">
          {lines.map((line) => (
            <LineCard
              key={line.id}
              line={line}
              canConfirm={canExecute && inProgress}
              onConfirm={() => setConfirmingLine(line)}
            />
          ))}
        </ol>
      </section>

      <ConfirmDialog request={confirm} onClose={() => setConfirm(null)} />
      <ReasonDialog request={reason} onClose={() => setReason(null)} />
      <AssignPickingDialog picking={picking} open={assigning} onOpenChange={setAssigning} />
      <ConfirmPickDialog
        pickingId={picking.id}
        line={confirmingLine}
        onClose={() => setConfirmingLine(null)}
      />
    </div>
  )
}
