import { MapPinCheck } from "lucide-react"
import { Link } from "react-router"

import { EmptyState, QueryError } from "@/components/data-states"
import { DeliveryStatusBadge } from "@/components/delivery-badges"
import { FilterSelect } from "@/components/filter-select"
import { PageHeader } from "@/components/page-header"
import { PaginationBar } from "@/components/pagination-bar"
import { SearchInput } from "@/components/search-input"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { useAuth } from "@/features/auth/auth-context"
import { useCustomerOptions, useCustomerScope } from "@/features/customers/use-customers"
import { destinationAddress } from "@/features/requests/request-format"
import { useShipments } from "@/features/shipments/use-shipments"
import { useListSearchParams } from "@/hooks/use-list-params"
import { usePageClamp } from "@/hooks/use-page-clamp"
import { enumFilter } from "@/lib/filters"
import { formatDate, pluralize } from "@/lib/format"
import { formatQuantity } from "@/lib/quantity"
import { SHIPMENT_STATUS_LABELS } from "@/lib/shipment-labels"
import type { ShipmentStatus } from "@/types/shipments"

export const DELIVERIES_PAGE_SIZE = 12
const QUEUE_STATUSES = ["OUT_FOR_DELIVERY", "FAILED_DELIVERY"] as const satisfies ShipmentStatus[]
const STATUS_OPTIONS = [
  { value: "OUT_FOR_DELIVERY", label: SHIPMENT_STATUS_LABELS.OUT_FOR_DELIVERY },
  { value: "FAILED_DELIVERY", label: "Entrega fallida o parcial" },
]

/** `/entregas`: cola «Para entregar» (tarjetas, apta para móvil). */
export function DeliveriesPage() {
  const scope = useCustomerScope()
  const { hasPermission } = useAuth()
  const list = useListSearchParams(["situacion", "cliente"] as const)
  const { update, filters } = list
  const customers = useCustomerOptions({ enabled: scope.canChooseCustomer })
  const canRecord = hasPermission("deliveries.record") && !scope.isExternal

  const { data, error, isPending, isError, isFetching, isPlaceholderData, refetch } = useShipments({
    page: list.page,
    page_size: DELIVERIES_PAGE_SIZE,
    q: list.q || undefined,
    delivery_state: "pending",
    status: enumFilter(filters.situacion, QUEUE_STATUSES),
    customer_id: filters.cliente || undefined,
  })
  usePageClamp(data, isPlaceholderData, list.page, (page) => update({ page }))
  const items = data?.items ?? []

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Entregas"
        description="Envíos para entregar: en reparto o con una entrega fallida o parcial pendiente."
      />
      <div className="flex flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
        <SearchInput
          label="Buscar entregas"
          placeholder="Número, seguimiento o destinatario…"
          value={list.q}
          onSearch={(q) => update({ q })}
          className="sm:max-w-sm"
        />
        <FilterSelect
          label="Filtrar por estado"
          allLabel="Todos los estados"
          value={filters.situacion}
          options={STATUS_OPTIONS}
          onChange={(situacion) => update({ filters: { situacion } })}
        />
        {scope.canChooseCustomer && (
          <FilterSelect
            label="Filtrar por cliente"
            allLabel="Todos los clientes"
            value={filters.cliente}
            options={customers.options}
            onChange={(cliente) => update({ filters: { cliente } })}
          />
        )}
      </div>
      {data && (
        <p className="text-sm text-muted-foreground">{pluralize(data.total, "envío", "envíos")}</p>
      )}
      {isPending && (
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          <span role="status" className="sr-only">
            Cargando entregas…
          </span>
          <Skeleton className="h-36 w-full" />
          <Skeleton className="h-36 w-full" />
        </div>
      )}
      {isError ? (
        <QueryError
          title="No se pudieron cargar las entregas."
          error={error}
          onRetry={() => void refetch()}
          retrying={isFetching}
        />
      ) : (
        !isPending &&
        (items.length === 0 ? (
          <EmptyState
            icon={list.hasFilters ? undefined : MapPinCheck}
            title={
              list.hasFilters
                ? "No hay entregas que coincidan con los filtros."
                : "No hay envíos para entregar."
            }
            action={
              list.hasFilters ? (
                <Button variant="outline" size="sm" onClick={list.clearFilters}>
                  Limpiar filtros
                </Button>
              ) : undefined
            }
          />
        ) : (
          <ul
            aria-label="Envíos para entregar"
            aria-busy={isPlaceholderData}
            className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3"
          >
            {items.map((shipment) => (
              <li key={shipment.id} aria-label={`Envío ${shipment.number}`}>
                <Card className="h-full gap-3 py-4">
                  <CardContent className="flex h-full flex-col gap-3 px-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <Link
                        to={`/entregas/${shipment.id}`}
                        className="font-mono font-medium hover:underline"
                      >
                        {shipment.number}
                      </Link>
                      <DeliveryStatusBadge
                        status={shipment.status}
                        deliveredQuantity={shipment.delivered_quantity}
                      />
                    </div>
                    <div className="flex flex-col gap-0.5 text-sm">
                      <span className="font-medium">
                        {shipment.destination?.recipient_name ?? "Sin destinatario"}
                      </span>
                      <span className="text-muted-foreground">
                        {destinationAddress(shipment.destination)}
                      </span>
                      {(!scope.isExternal || scope.canChooseCustomer) && (
                        <span className="text-xs text-muted-foreground">
                          {shipment.customer_name}
                        </span>
                      )}
                      <span className="font-mono text-xs text-muted-foreground">
                        {shipment.tracking_code}
                      </span>
                    </div>
                    <div className="mt-auto flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
                      {shipment.pending_quantity !== undefined && (
                        <span>Pendiente: {formatQuantity(shipment.pending_quantity)}</span>
                      )}
                      {shipment.delivery_attempts_count !== undefined && (
                        <span>
                          {pluralize(shipment.delivery_attempts_count, "intento", "intentos")}
                        </span>
                      )}
                      {shipment.scheduled_for && (
                        <span>Programada: {formatDate(shipment.scheduled_for)}</span>
                      )}
                    </div>
                    <Button
                      asChild
                      size="lg"
                      className="min-h-11"
                      variant={canRecord ? "default" : "outline"}
                    >
                      <Link to={`/entregas/${shipment.id}`}>
                        {canRecord ? "Registrar entrega" : "Ver entrega"}
                      </Link>
                    </Button>
                  </CardContent>
                </Card>
              </li>
            ))}
          </ul>
        ))
      )}
      {data && !isError && data.total > 0 && (
        <PaginationBar
          page={data.page}
          pages={data.pages}
          pageSize={data.page_size}
          total={data.total}
          onPageChange={(page) => update({ page })}
          disabled={isFetching}
        />
      )}
    </div>
  )
}
