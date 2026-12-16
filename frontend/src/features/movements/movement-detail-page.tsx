import { ArrowLeft, Undo2 } from "lucide-react"
import { useState } from "react"
import { Link, useParams } from "react-router"

import { QueryError } from "@/components/data-states"
import { DetailList } from "@/components/detail-list"
import { MovementTypeBadge, StockStatusBadge } from "@/components/inventory-badges"
import { ReasonDialog, type ReasonRequest } from "@/components/reason-dialog"
import { ToneBadge } from "@/components/status-badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { useAuth } from "@/features/auth/auth-context"
import { useCustomerScope } from "@/features/customers/use-customers"
import { isReversible } from "@/features/inventory/operation-schema"
import { useMovement, useReverseMovement } from "@/features/inventory/use-inventory"
import { formatDateTime } from "@/lib/format"
import { formatQuantity } from "@/lib/quantity"

export function MovementDetailPage() {
  const { movementId = "" } = useParams()
  const { hasPermission } = useAuth()
  const scope = useCustomerScope()
  const { data: movement, error, isPending, isError, isFetching, refetch } = useMovement(movementId)
  const reverse = useReverseMovement()
  const [reason, setReason] = useState<ReasonRequest | null>(null)

  const back = (
    <Button variant="ghost" size="sm" asChild className="w-fit">
      <Link to="/movimientos">
        <ArrowLeft aria-hidden="true" />
        Movimientos
      </Link>
    </Button>
  )

  if (isPending) {
    return (
      <div className="flex flex-col gap-6">
        {back}
        <span role="status" className="sr-only">
          Cargando movimiento…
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
          title="No se pudo cargar el movimiento."
          error={error}
          onRetry={() => void refetch()}
          retrying={isFetching}
        />
      </div>
    )
  }

  const canReverse = !scope.isExternal && hasPermission("inventory.move") && isReversible(movement)

  return (
    <div className="flex flex-col gap-6">
      {back}
      <div className="flex flex-col gap-3 lg:flex-row lg:items-end lg:justify-between">
        <div className="flex min-w-0 flex-col gap-1">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="font-mono text-2xl font-semibold tracking-tight">{movement.number}</h1>
            <MovementTypeBadge type={movement.movement_type} />
            {movement.reversed_by_movement_id && <ToneBadge tone="neutral">Revertido</ToneBadge>}
          </div>
          <p className="text-sm text-muted-foreground">
            {movement.customer_name} · {formatDateTime(movement.created_at)}
          </p>
        </div>
        {canReverse && (
          <Button
            variant="outline"
            onClick={() =>
              setReason({
                title: `¿Revertir el movimiento ${movement.number}?`,
                description:
                  "Se registrará un movimiento compensatorio con origen y destino invertidos. La existencia debe seguir en su lugar. Un movimiento se revierte una sola vez.",
                confirmLabel: "Revertir",
                destructive: true,
                onConfirm: (text) => reverse.mutateAsync({ id: movement.id, reason: text ?? "" }),
              })
            }
          >
            <Undo2 aria-hidden="true" />
            Revertir
          </Button>
        )}
      </div>

      <Card className="gap-4">
        <CardHeader>
          <CardTitle className="text-base">Detalle del movimiento</CardTitle>
        </CardHeader>
        <CardContent>
          <DetailList
            items={[
              {
                label: "Producto",
                value: (
                  <>
                    <span className="font-mono">{movement.product_sku}</span> ·{" "}
                    {movement.product_name}
                  </>
                ),
                wide: true,
              },
              { label: "Lote", value: movement.lot_code },
              { label: "Serie", value: movement.serial_number },
              { label: "Cantidad", value: formatQuantity(movement.quantity) },
              { label: "Cliente", value: movement.customer_name },
              {
                label: "Origen",
                value: movement.from_location_code && (
                  <span className="flex flex-wrap items-center gap-2">
                    <span className="font-mono">{movement.from_location_code}</span>
                    {movement.from_status && <StockStatusBadge status={movement.from_status} />}
                  </span>
                ),
              },
              {
                label: "Destino",
                value: movement.to_location_code && (
                  <span className="flex flex-wrap items-center gap-2">
                    <span className="font-mono">{movement.to_location_code}</span>
                    {movement.to_status && <StockStatusBadge status={movement.to_status} />}
                  </span>
                ),
              },
              {
                label: "Referencia",
                value:
                  movement.reference_number ??
                  (movement.reference_type
                    ? `${movement.reference_type} ${movement.reference_id ?? ""}`.trim()
                    : null),
              },
              { label: "Registrado por", value: movement.created_by?.full_name },
              {
                label: "Revierte a",
                value: movement.reverses_movement_id && (
                  <Link
                    to={`/movimientos/${movement.reverses_movement_id}`}
                    className="hover:underline"
                  >
                    Ver movimiento original
                  </Link>
                ),
              },
              {
                label: "Revertido por",
                value: movement.reversed_by_movement_id && (
                  <Link
                    to={`/movimientos/${movement.reversed_by_movement_id}`}
                    className="hover:underline"
                  >
                    Ver reversión
                  </Link>
                ),
              },
              { label: "Motivo", value: movement.reason, wide: true },
            ]}
          />
        </CardContent>
      </Card>
      <ReasonDialog request={reason} onClose={() => setReason(null)} />
    </div>
  )
}
