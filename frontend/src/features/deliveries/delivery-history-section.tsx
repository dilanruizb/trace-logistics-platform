import { Link } from "react-router"

import { QueryError } from "@/components/data-states"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { AttemptsList } from "@/features/deliveries/attempts-list"
import { useDelivery } from "@/features/deliveries/use-deliveries"
import { useAuth } from "@/features/auth/auth-context"

/**
 * Intentos de entrega y evidencias de un envío (solo lectura; el registro vive en `/entregas`).
 * Se usa en el detalle del envío y en el seguimiento. Requiere `deliveries.read`.
 */
export function DeliveryHistorySection({
  shipmentId,
  showLink = true,
}: {
  shipmentId: string
  showLink?: boolean
}) {
  const { user, hasPermission } = useAuth()
  const canRead = hasPermission("deliveries.read")
  const { data, error, isPending, isError, isFetching, refetch } = useDelivery(shipmentId, {
    enabled: canRead,
  })
  if (!canRead) return null
  if (isPending) {
    return (
      <div className="flex flex-col gap-3">
        <span role="status" className="sr-only">
          Cargando entregas…
        </span>
        <Skeleton className="h-16 w-full" />
      </div>
    )
  }
  if (isError) {
    return (
      <QueryError
        title="No se pudieron cargar las entregas."
        error={error}
        onRetry={() => void refetch()}
        retrying={isFetching}
      />
    )
  }
  const canVoid = hasPermission("deliveries.manage") && user?.user_type === "internal"
  return (
    <div className="flex flex-col gap-3">
      {showLink &&
        (data.can_record || data.can_reschedule) &&
        hasPermission("deliveries.record") && (
          <Button asChild size="sm" className="w-fit">
            <Link to={`/entregas/${shipmentId}`}>Ir a registrar la entrega</Link>
          </Button>
        )}
      <AttemptsList attempts={data.attempts} canVoid={canVoid} />
    </div>
  )
}
