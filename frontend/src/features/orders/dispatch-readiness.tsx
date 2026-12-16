import { CircleCheck, CircleX } from "lucide-react"

import { QueryError } from "@/components/data-states"
import { ToneBadge } from "@/components/status-badge"
import { Skeleton } from "@/components/ui/skeleton"
import { useDispatchReadiness } from "@/features/orders/use-orders"

/** Controles previos al despacho (`GET /orders/{id}/dispatch-readiness`). */
export function DispatchReadinessPanel({ orderId }: { orderId: string }) {
  const query = useDispatchReadiness(orderId)

  if (query.isPending) {
    return (
      <div className="flex flex-col gap-2">
        <span role="status" className="sr-only">
          Verificando si el pedido está listo para despacho…
        </span>
        <Skeleton className="h-6 w-40" />
        <Skeleton className="h-16 w-full" />
      </div>
    )
  }
  if (query.isError) {
    return (
      <QueryError
        title="No se pudo verificar si el pedido está listo para despacho."
        error={query.error}
        onRetry={() => void query.refetch()}
        retrying={query.isFetching}
      />
    )
  }

  const { ready, checks } = query.data
  return (
    <div className="flex flex-col gap-3">
      <div>
        <ToneBadge tone={ready ? "success" : "warning"}>
          {ready ? "Listo para despacho" : "Todavía no está listo para despacho"}
        </ToneBadge>
      </div>
      <ul aria-label="Controles de despacho" className="flex flex-col gap-2">
        {checks.map((check) => (
          <li key={check.code} className="flex items-start gap-2 text-sm">
            {check.ok ? (
              <CircleCheck
                className="mt-0.5 size-4 shrink-0 text-emerald-600"
                aria-label="Cumplido"
              />
            ) : (
              <CircleX className="mt-0.5 size-4 shrink-0 text-destructive" aria-label="Pendiente" />
            )}
            <span className={check.ok ? "text-muted-foreground" : undefined}>{check.message}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}
