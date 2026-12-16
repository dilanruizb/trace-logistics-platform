import { ClipboardList } from "lucide-react"
import { Link } from "react-router"

import { EmptyState, QueryError, TableSkeletonRows } from "@/components/data-states"
import { FilterSelect } from "@/components/filter-select"
import { OrderStatusBadge, PriorityBadge } from "@/components/order-badges"
import { PageHeader } from "@/components/page-header"
import { PaginationBar } from "@/components/pagination-bar"
import { SearchInput } from "@/components/search-input"
import { ToneBadge } from "@/components/status-badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardFooter, CardHeader } from "@/components/ui/card"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { useCustomerOptions, useCustomerScope } from "@/features/customers/use-customers"
import { DateFilter } from "@/features/movements/date-filter"
import { useOrders } from "@/features/orders/use-orders"
import { useWarehouseAccess, useWarehouseOptions } from "@/features/warehouses/use-warehouses"
import { useListSearchParams } from "@/hooks/use-list-params"
import { usePageClamp } from "@/hooks/use-page-clamp"
import { formatPlainDate, optionsFrom } from "@/lib/catalog-labels"
import { pluralize } from "@/lib/format"
import { ORDER_STATUS_LABELS, ORDER_TYPE_LABELS, PRIORITY_LABELS } from "@/lib/order-labels"
import { enumFilter } from "@/lib/filters"
import { cn } from "@/lib/utils"
import { ORDER_STATUSES, ORDER_TYPES } from "@/types/orders"
import { PRIORITIES } from "@/types/requests"

export const ORDERS_PAGE_SIZE = 20
const STATUS_OPTIONS = optionsFrom(ORDER_STATUS_LABELS, ORDER_STATUSES)
const TYPE_OPTIONS = optionsFrom(ORDER_TYPE_LABELS, ORDER_TYPES)
const PRIORITY_OPTIONS = optionsFrom(PRIORITY_LABELS, PRIORITIES)

export function OrdersPage() {
  const scope = useCustomerScope()
  const access = useWarehouseAccess()
  const list = useListSearchParams([
    "situacion",
    "tipo",
    "prioridad",
    "cliente",
    "deposito",
    "desde",
    "hasta",
  ] as const)
  const { update, filters } = list
  const customers = useCustomerOptions({ enabled: scope.canChooseCustomer })
  const warehouses = useWarehouseOptions({ enabled: access.canRead })

  const { data, error, isPending, isError, isFetching, isPlaceholderData, refetch } = useOrders({
    page: list.page,
    page_size: ORDERS_PAGE_SIZE,
    q: list.q || undefined,
    status: enumFilter(filters.situacion, ORDER_STATUSES),
    order_type: enumFilter(filters.tipo, ORDER_TYPES),
    priority: enumFilter(filters.prioridad, PRIORITIES),
    customer_id: filters.cliente || undefined,
    warehouse_id: filters.deposito || undefined,
    date_from: filters.desde || undefined,
    date_to: filters.hasta || undefined,
  })
  usePageClamp(data, isPlaceholderData, list.page, (page) => update({ page }))
  const items = data?.items ?? []

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Pedidos"
        description="Solicitudes aprobadas de despacho o retiro, con sus reservas y preparación."
      />
      <Card className="gap-0 py-0">
        <CardHeader className="flex flex-col gap-3 border-b px-4 py-4 [.border-b]:pb-4">
          <div className="flex w-full flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
            <SearchInput
              label="Buscar pedidos"
              placeholder="Número de pedido o solicitud…"
              value={list.q}
              onSearch={(q) => update({ q })}
            />
            <FilterSelect
              label="Filtrar por estado"
              allLabel="Todos los estados"
              value={filters.situacion}
              options={STATUS_OPTIONS}
              onChange={(situacion) => update({ filters: { situacion } })}
            />
            <FilterSelect
              label="Filtrar por tipo"
              allLabel="Todos los tipos"
              value={filters.tipo}
              options={TYPE_OPTIONS}
              onChange={(tipo) => update({ filters: { tipo } })}
            />
            <FilterSelect
              label="Filtrar por prioridad"
              allLabel="Todas las prioridades"
              value={filters.prioridad}
              options={PRIORITY_OPTIONS}
              onChange={(prioridad) => update({ filters: { prioridad } })}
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
            {access.canRead && (
              <FilterSelect
                label="Filtrar por depósito"
                allLabel="Todos los depósitos"
                value={filters.deposito}
                options={warehouses.options}
                onChange={(deposito) => update({ filters: { deposito } })}
              />
            )}
            <DateFilter
              label="Desde"
              value={filters.desde}
              onChange={(desde) => update({ filters: { desde } })}
            />
            <DateFilter
              label="Hasta"
              value={filters.hasta}
              onChange={(hasta) => update({ filters: { hasta } })}
            />
          </div>
          {data && (
            <p className="text-sm text-muted-foreground">
              {pluralize(data.total, "pedido", "pedidos")}
            </p>
          )}
        </CardHeader>
        <CardContent className="px-0">
          {isPending && (
            <span role="status" className="sr-only">
              Cargando pedidos…
            </span>
          )}
          {isError ? (
            <div className="p-4">
              <QueryError
                title="No se pudieron cargar los pedidos."
                error={error}
                onRetry={() => void refetch()}
                retrying={isFetching}
              />
            </div>
          ) : !isPending && items.length === 0 ? (
            <EmptyState
              icon={list.hasFilters ? undefined : ClipboardList}
              title={
                list.hasFilters
                  ? "No hay pedidos que coincidan con los filtros."
                  : "Todavía no hay pedidos."
              }
              description={
                list.hasFilters
                  ? undefined
                  : "Los pedidos se generan al aprobarse una solicitud de despacho o retiro."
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
            <Table
              aria-label="Pedidos"
              aria-busy={isPending || isPlaceholderData}
              className={cn(isPlaceholderData && "opacity-60 transition-opacity")}
            >
              <TableHeader className="bg-muted/40">
                <TableRow className="hover:bg-transparent">
                  <TableHead className="px-4">Pedido</TableHead>
                  <TableHead className="hidden px-4 md:table-cell">Cliente</TableHead>
                  <TableHead className="hidden px-4 sm:table-cell">Depósito</TableHead>
                  <TableHead className="hidden px-4 lg:table-cell">Prioridad</TableHead>
                  <TableHead className="hidden px-4 lg:table-cell">Fecha requerida</TableHead>
                  <TableHead className="px-4">Estado</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {isPending ? (
                  <TableSkeletonRows columns={6} />
                ) : (
                  items.map((order) => (
                    <TableRow key={order.id}>
                      <TableCell className="px-4 py-3">
                        <div className="flex min-w-0 flex-col gap-0.5">
                          <Link
                            to={`/pedidos/${order.id}`}
                            className="font-mono font-medium hover:underline"
                          >
                            {order.number}
                          </Link>
                          <span className="max-w-72 truncate text-xs text-muted-foreground">
                            {ORDER_TYPE_LABELS[order.order_type]} · {order.request_number}
                          </span>
                        </div>
                      </TableCell>
                      <TableCell className="hidden max-w-56 truncate px-4 py-3 md:table-cell">
                        {order.customer_name}
                      </TableCell>
                      <TableCell className="hidden px-4 py-3 font-mono text-sm sm:table-cell">
                        {order.warehouse_code}
                      </TableCell>
                      <TableCell className="hidden px-4 py-3 lg:table-cell">
                        <PriorityBadge priority={order.priority} />
                      </TableCell>
                      <TableCell className="hidden px-4 py-3 text-muted-foreground lg:table-cell">
                        {formatPlainDate(order.required_date)}
                      </TableCell>
                      <TableCell className="px-4 py-3">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <OrderStatusBadge status={order.status} />
                          {order.ready_for_dispatch && (
                            <ToneBadge tone="success">Listo para despacho</ToneBadge>
                          )}
                        </div>
                      </TableCell>
                    </TableRow>
                  ))
                )}
              </TableBody>
            </Table>
          )}
        </CardContent>
        {data && !isError && data.total > 0 && (
          <CardFooter className="border-t px-4 py-3 [.border-t]:pt-3">
            <div className="w-full">
              <PaginationBar
                page={data.page}
                pages={data.pages}
                pageSize={data.page_size}
                total={data.total}
                onPageChange={(page) => update({ page })}
                disabled={isFetching}
              />
            </div>
          </CardFooter>
        )}
      </Card>
    </div>
  )
}
