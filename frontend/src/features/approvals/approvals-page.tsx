import { BadgeCheck, Settings2 } from "lucide-react"
import { Link } from "react-router"

import { EmptyState, QueryError, TableSkeletonRows } from "@/components/data-states"
import { FilterSelect } from "@/components/filter-select"
import { PriorityBadge } from "@/components/order-badges"
import { PageHeader } from "@/components/page-header"
import { PaginationBar } from "@/components/pagination-bar"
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
import { countingApprovals } from "@/features/requests/request-format"
import { usePendingApprovals } from "@/features/requests/use-requests"
import { useRequestWarehouseOptions } from "@/features/requests/use-request-warehouses"
import { useListSearchParams } from "@/hooks/use-list-params"
import { usePageClamp } from "@/hooks/use-page-clamp"
import { formatPlainDate, optionsFrom } from "@/lib/catalog-labels"
import { formatDateTime, pluralize } from "@/lib/format"
import { PRIORITY_LABELS, REQUEST_TYPE_LABELS } from "@/lib/order-labels"
import { enumFilter } from "@/lib/filters"
import { cn } from "@/lib/utils"
import { PRIORITIES, REQUEST_TYPES } from "@/types/requests"

export const APPROVALS_PAGE_SIZE = 20
const TYPE_OPTIONS = optionsFrom(REQUEST_TYPE_LABELS, REQUEST_TYPES)
const PRIORITY_OPTIONS = optionsFrom(PRIORITY_LABELS, PRIORITIES)

/** Bandeja de solicitudes que el usuario puede decidir (`GET /approvals/pending`). */
export function ApprovalsPage() {
  const { hasPermission } = useAuth()
  const scope = useCustomerScope()
  const list = useListSearchParams(["tipo", "prioridad", "cliente", "deposito"] as const)
  const { update, filters } = list
  const customers = useCustomerOptions({ enabled: scope.canChooseCustomer })
  const warehouses = useRequestWarehouseOptions()

  const { data, error, isPending, isError, isFetching, isPlaceholderData, refetch } =
    usePendingApprovals({
      page: list.page,
      page_size: APPROVALS_PAGE_SIZE,
      request_type: enumFilter(filters.tipo, REQUEST_TYPES),
      priority: enumFilter(filters.prioridad, PRIORITIES),
      customer_id: filters.cliente || undefined,
      warehouse_id: filters.deposito || undefined,
    })
  usePageClamp(data, isPlaceholderData, list.page, (page) => update({ page }))
  const items = data?.items ?? []

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Aprobaciones pendientes"
        description="Solicitudes enviadas que esperan tu decisión."
        actions={
          hasPermission("approvals.manage") && (
            <Button variant="outline" asChild>
              <Link to="/politicas-aprobacion">
                <Settings2 aria-hidden="true" />
                Políticas
              </Link>
            </Button>
          )
        }
      />
      <Card className="gap-0 py-0">
        <CardHeader className="flex flex-col gap-3 border-b px-4 py-4 [.border-b]:pb-4">
          <div className="flex w-full flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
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
            {warehouses.enabled && (
              <FilterSelect
                label="Filtrar por depósito"
                allLabel="Todos los depósitos"
                value={filters.deposito}
                options={warehouses.options}
                onChange={(deposito) => update({ filters: { deposito } })}
              />
            )}
          </div>
          {data && (
            <p className="text-sm text-muted-foreground">
              {pluralize(data.total, "solicitud pendiente", "solicitudes pendientes")}
            </p>
          )}
        </CardHeader>
        <CardContent className="px-0">
          {isPending && (
            <span role="status" className="sr-only">
              Cargando aprobaciones pendientes…
            </span>
          )}
          {isError ? (
            <div className="p-4">
              <QueryError
                title="No se pudieron cargar las aprobaciones pendientes."
                error={error}
                onRetry={() => void refetch()}
                retrying={isFetching}
              />
            </div>
          ) : !isPending && items.length === 0 ? (
            <EmptyState
              icon={list.hasFilters ? undefined : BadgeCheck}
              title={
                list.hasFilters
                  ? "No hay solicitudes pendientes que coincidan con los filtros."
                  : "No tenés solicitudes pendientes de decisión."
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
              aria-label="Aprobaciones pendientes"
              aria-busy={isPending || isPlaceholderData}
              className={cn(isPlaceholderData && "opacity-60 transition-opacity")}
            >
              <TableHeader className="bg-muted/40">
                <TableRow className="hover:bg-transparent">
                  <TableHead className="px-4">Solicitud</TableHead>
                  <TableHead className="hidden px-4 md:table-cell">Cliente</TableHead>
                  <TableHead className="hidden px-4 sm:table-cell">Prioridad</TableHead>
                  <TableHead className="hidden px-4 lg:table-cell">Fecha requerida</TableHead>
                  <TableHead className="px-4">Aprobaciones</TableHead>
                  <TableHead className="px-4">
                    <span className="sr-only">Acciones</span>
                  </TableHead>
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
                          <span className="font-mono font-medium">{request.number}</span>
                          <span className="max-w-72 truncate text-xs text-muted-foreground">
                            {REQUEST_TYPE_LABELS[request.request_type]} · {request.warehouse_code} ·{" "}
                            {request.requested_by.full_name} ·{" "}
                            {formatDateTime(request.submitted_at)}
                          </span>
                        </div>
                      </TableCell>
                      <TableCell className="hidden max-w-56 truncate px-4 py-3 md:table-cell">
                        {request.customer_name}
                      </TableCell>
                      <TableCell className="hidden px-4 py-3 sm:table-cell">
                        <PriorityBadge priority={request.priority} />
                      </TableCell>
                      <TableCell className="hidden px-4 py-3 text-muted-foreground lg:table-cell">
                        {formatPlainDate(request.required_date)}
                      </TableCell>
                      <TableCell className="px-4 py-3 text-sm tabular-nums">
                        {countingApprovals(request).length} de {request.required_approvals}
                      </TableCell>
                      <TableCell className="px-4 py-3 text-right">
                        <Button size="sm" asChild>
                          <Link
                            to={`/aprobaciones/${request.id}`}
                            aria-label={`Revisar ${request.number}`}
                          >
                            Revisar
                          </Link>
                        </Button>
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
