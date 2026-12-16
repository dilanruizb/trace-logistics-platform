import { ClipboardList, Plus } from "lucide-react"
import { Link } from "react-router"

import { EmptyState, QueryError, TableSkeletonRows } from "@/components/data-states"
import { FilterSelect } from "@/components/filter-select"
import { PriorityBadge, RequestStatusBadge } from "@/components/order-badges"
import { PageHeader } from "@/components/page-header"
import { PaginationBar } from "@/components/pagination-bar"
import { SearchInput } from "@/components/search-input"
import { ToggleFilter } from "@/components/toggle-filter"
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
import { useAuth } from "@/features/auth/auth-context"
import { useCustomerOptions, useCustomerScope } from "@/features/customers/use-customers"
import { DateFilter } from "@/features/movements/date-filter"
import { useRequests } from "@/features/requests/use-requests"
import { useRequestWarehouseOptions } from "@/features/requests/use-request-warehouses"
import { useListSearchParams } from "@/hooks/use-list-params"
import { usePageClamp } from "@/hooks/use-page-clamp"
import { formatPlainDate, optionsFrom } from "@/lib/catalog-labels"
import { formatDateTime, pluralize } from "@/lib/format"
import { PRIORITY_LABELS, REQUEST_STATUS_LABELS, REQUEST_TYPE_LABELS } from "@/lib/order-labels"
import { enumFilter } from "@/lib/filters"
import { cn } from "@/lib/utils"
import { PRIORITIES, REQUEST_STATUSES, REQUEST_TYPES } from "@/types/requests"

export const REQUESTS_PAGE_SIZE = 20
const TYPE_OPTIONS = optionsFrom(REQUEST_TYPE_LABELS, REQUEST_TYPES)
const STATUS_OPTIONS = optionsFrom(REQUEST_STATUS_LABELS, REQUEST_STATUSES)
const PRIORITY_OPTIONS = optionsFrom(PRIORITY_LABELS, PRIORITIES)

export function RequestsPage() {
  const { hasPermission } = useAuth()
  const scope = useCustomerScope()
  const list = useListSearchParams([
    "tipo",
    "situacion",
    "prioridad",
    "cliente",
    "deposito",
    "desde",
    "hasta",
    "mias",
  ] as const)
  const { update, filters } = list
  const customers = useCustomerOptions({ enabled: scope.canChooseCustomer })
  const warehouses = useRequestWarehouseOptions()

  const { data, error, isPending, isError, isFetching, isPlaceholderData, refetch } = useRequests({
    page: list.page,
    page_size: REQUESTS_PAGE_SIZE,
    q: list.q || undefined,
    request_type: enumFilter(filters.tipo, REQUEST_TYPES),
    status: enumFilter(filters.situacion, REQUEST_STATUSES),
    priority: enumFilter(filters.prioridad, PRIORITIES),
    customer_id: filters.cliente || undefined,
    warehouse_id: filters.deposito || undefined,
    date_from: filters.desde || undefined,
    date_to: filters.hasta || undefined,
    requested_by_me: filters.mias === "si" ? true : undefined,
  })
  usePageClamp(data, isPlaceholderData, list.page, (page) => update({ page }))

  const canCreate = hasPermission("orders.create")
  const items = data?.items ?? []

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Solicitudes"
        description="Pedidos de despacho, retiro o ingreso de mercadería, con su aprobación."
        actions={
          canCreate && (
            <Button asChild>
              <Link to="/solicitudes/nueva">
                <Plus aria-hidden="true" />
                Nueva solicitud
              </Link>
            </Button>
          )
        }
      />
      <Card className="gap-0 py-0">
        <CardHeader className="flex flex-col gap-3 border-b px-4 py-4 [.border-b]:pb-4">
          <div className="flex w-full flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
            <SearchInput
              label="Buscar solicitudes"
              placeholder="Número, destinatario o proveedor…"
              value={list.q}
              onSearch={(q) => update({ q })}
            />
            <FilterSelect
              label="Filtrar por tipo"
              allLabel="Todos los tipos"
              value={filters.tipo}
              options={TYPE_OPTIONS}
              onChange={(tipo) => update({ filters: { tipo } })}
            />
            <FilterSelect
              label="Filtrar por estado"
              allLabel="Todos los estados"
              value={filters.situacion}
              options={STATUS_OPTIONS}
              onChange={(situacion) => update({ filters: { situacion } })}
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
            {warehouses.enabled && (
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
            <ToggleFilter
              label="Mis solicitudes"
              checked={filters.mias === "si"}
              onChange={(checked) => update({ filters: { mias: checked ? "si" : "" } })}
            />
          </div>
          {data && (
            <p className="text-sm text-muted-foreground">
              {pluralize(data.total, "solicitud", "solicitudes")}
            </p>
          )}
        </CardHeader>
        <CardContent className="px-0">
          {isPending && (
            <span role="status" className="sr-only">
              Cargando solicitudes…
            </span>
          )}
          {isError ? (
            <div className="p-4">
              <QueryError
                title="No se pudieron cargar las solicitudes."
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
                  ? "No hay solicitudes que coincidan con los filtros."
                  : "Todavía no hay solicitudes."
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
              aria-label="Solicitudes"
              aria-busy={isPending || isPlaceholderData}
              className={cn(isPlaceholderData && "opacity-60 transition-opacity")}
            >
              <TableHeader className="bg-muted/40">
                <TableRow className="hover:bg-transparent">
                  <TableHead className="px-4">Solicitud</TableHead>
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
                  items.map((request) => (
                    <TableRow key={request.id}>
                      <TableCell className="px-4 py-3">
                        <div className="flex min-w-0 flex-col gap-0.5">
                          <Link
                            to={`/solicitudes/${request.id}`}
                            className="font-mono font-medium hover:underline"
                          >
                            {request.number}
                          </Link>
                          <span className="max-w-72 truncate text-xs text-muted-foreground">
                            {REQUEST_TYPE_LABELS[request.request_type]} ·{" "}
                            {request.requested_by.full_name} · {formatDateTime(request.created_at)}
                          </span>
                        </div>
                      </TableCell>
                      <TableCell className="hidden max-w-56 truncate px-4 py-3 md:table-cell">
                        {request.customer_name}
                      </TableCell>
                      <TableCell className="hidden px-4 py-3 font-mono text-sm sm:table-cell">
                        {request.warehouse_code}
                      </TableCell>
                      <TableCell className="hidden px-4 py-3 lg:table-cell">
                        <PriorityBadge priority={request.priority} />
                      </TableCell>
                      <TableCell className="hidden px-4 py-3 text-muted-foreground lg:table-cell">
                        {formatPlainDate(request.required_date)}
                      </TableCell>
                      <TableCell className="px-4 py-3">
                        <div className="flex flex-col items-start gap-1">
                          <RequestStatusBadge status={request.status} />
                          {request.order_number && (
                            <span className="font-mono text-xs text-muted-foreground">
                              {request.order_number}
                            </span>
                          )}
                          {request.receipt_order_number && (
                            <span className="font-mono text-xs text-muted-foreground">
                              {request.receipt_order_number}
                            </span>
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
