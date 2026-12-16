import { History } from "lucide-react"

import { EmptyState, QueryError } from "@/components/data-states"
import { Skeleton } from "@/components/ui/skeleton"
import { useOrderHistory } from "@/features/orders/use-orders"
import { formatDateTime } from "@/lib/format"
import { orderEventLabel, orderStatusLabel } from "@/lib/order-labels"

/** Historial del pedido (`order_events`) como línea de tiempo, más reciente primero. */
export function OrderHistory({ orderId }: { orderId: string }) {
  const query = useOrderHistory(orderId)

  if (query.isPending) {
    return (
      <div className="flex flex-col gap-3">
        <span role="status" className="sr-only">
          Cargando historial…
        </span>
        <Skeleton className="h-10 w-full" />
        <Skeleton className="h-10 w-full" />
      </div>
    )
  }
  if (query.isError) {
    return (
      <QueryError
        title="No se pudo cargar el historial del pedido."
        error={query.error}
        onRetry={() => void query.refetch()}
        retrying={query.isFetching}
      />
    )
  }
  const events = [...query.data].sort((a, b) => b.created_at.localeCompare(a.created_at))
  if (events.length === 0) {
    return <EmptyState icon={History} title="El pedido todavía no tiene eventos." />
  }

  return (
    <ol aria-label="Historial del pedido" className="relative flex flex-col gap-5 border-l pl-5">
      {events.map((event) => (
        <li key={event.id} className="relative">
          <span
            className="absolute top-1.5 -left-[25px] size-2.5 rounded-full border-2 border-background bg-primary"
            aria-hidden="true"
          />
          <div className="flex flex-col gap-0.5">
            <p className="text-sm font-medium">{orderEventLabel(event.event_type)}</p>
            {(event.from_status || event.to_status) && (
              <p className="text-xs text-muted-foreground">
                {event.from_status ? `${orderStatusLabel(event.from_status)} → ` : ""}
                {orderStatusLabel(event.to_status)}
              </p>
            )}
            {event.notes && <p className="text-sm">{event.notes}</p>}
            <p className="text-xs text-muted-foreground">
              {event.actor?.full_name ?? "Sistema"} · {formatDateTime(event.created_at)}
            </p>
          </div>
        </li>
      ))}
    </ol>
  )
}
