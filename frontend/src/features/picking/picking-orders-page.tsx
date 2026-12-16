import { PackageOpen } from "lucide-react"
import { Link } from "react-router"

import { EmptyState, QueryError, TableSkeletonRows } from "@/components/data-states"
import { FilterSelect } from "@/components/filter-select"
import { PickingStatusBadge } from "@/components/order-badges"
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
import { useCustomerOptions, useCustomerScope } from "@/features/customers/use-customers"
import { usePickingOrders } from "@/features/picking/use-picking"
import { useWarehouseAccess, useWarehouseOptions } from "@/features/warehouses/use-warehouses"
import { useListSearchParams } from "@/hooks/use-list-params"
import { usePageClamp } from "@/hooks/use-page-clamp"
import { optionsFrom } from "@/lib/catalog-labels"
import { formatDateTime, pluralize } from "@/lib/format"
import { PICKING_STATUS_LABELS } from "@/lib/order-labels"
import { enumFilter } from "@/lib/filters"
import { cn } from "@/lib/utils"
import { PICKING_STATUSES } from "@/types/picking"

export const PICKING_PAGE_SIZE = 20
const STATUS_OPTIONS = optionsFrom(PICKING_STATUS_LABELS, PICKING_STATUSES)

export function PickingOrdersPage() {
  const scope = useCustomerScope()
  const access = useWarehouseAccess()
  const list = useListSearchParams(["situacion", "cliente", "deposito", "mias"] as const)
  const { update, filters } = list
  const customers = useCustomerOptions({ enabled: scope.canChooseCustomer })
  const warehouses = useWarehouseOptions({ enabled: access.canRead })

  const { data, error, isPending, isError, isFetching, isPlaceholderData, refetch } =
    usePickingOrders({
      page: list.page,
      page_size: PICKING_PAGE_SIZE,
      q: list.q || undefined,
      status: enumFilter(filters.situacion, PICKING_STATUSES),
      customer_id: filters.cliente || undefined,
      warehouse_id: filters.deposito || undefined,
      assigned_to_me: filters.mias === "si" ? true : undefined,
    })
  usePageClamp(data, isPlaceholderData, list.page, (page) => update({ page }))
  const items = data?.items ?? []

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Preparación"
        description="Órdenes de preparación (picking): qué recoger, de dónde y hacia la zona de despacho."
      />
      <Card className="gap-0 py-0">
        <CardHeader className="flex flex-col gap-3 border-b px-4 py-4 [.border-b]:pb-4">
          <div className="flex w-full flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
            <SearchInput
              label="Buscar preparaciones"
              placeholder="Número de preparación o pedido…"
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
            <ToggleFilter
              label="Asignadas a mí"
              checked={filters.mias === "si"}
              onChange={(checked) => update({ filters: { mias: checked ? "si" : "" } })}
            />
          </div>
          {data && (
            <p className="text-sm text-muted-foreground">
              {pluralize(data.total, "orden de preparación", "órdenes de preparación")}
            </p>
          )}
        </CardHeader>
        <CardContent className="px-0">
          {isPending && (
            <span role="status" className="sr-only">
              Cargando órdenes de preparación…
            </span>
          )}
          {isError ? (
            <div className="p-4">
              <QueryError
                title="No se pudieron cargar las órdenes de preparación."
                error={error}
                onRetry={() => void refetch()}
                retrying={isFetching}
              />
            </div>
          ) : !isPending && items.length === 0 ? (
            <EmptyState
              icon={list.hasFilters ? undefined : PackageOpen}
              title={
                list.hasFilters
                  ? "No hay preparaciones que coincidan con los filtros."
                  : "Todavía no hay órdenes de preparación."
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
              aria-label="Órdenes de preparación"
              aria-busy={isPending || isPlaceholderData}
              className={cn(isPlaceholderData && "opacity-60 transition-opacity")}
            >
              <TableHeader className="bg-muted/40">
                <TableRow className="hover:bg-transparent">
                  <TableHead className="px-4">Preparación</TableHead>
                  <TableHead className="hidden px-4 md:table-cell">Cliente</TableHead>
                  <TableHead className="hidden px-4 lg:table-cell">Despacho</TableHead>
                  <TableHead className="hidden px-4 sm:table-cell">Asignada a</TableHead>
                  <TableHead className="px-4">Avance</TableHead>
                  <TableHead className="px-4">Estado</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {isPending ? (
                  <TableSkeletonRows columns={6} />
                ) : (
                  items.map((picking) => {
                    const active = picking.lines.filter((line) => line.status !== "CANCELLED")
                    const done = active.filter((line) => line.status !== "PENDING").length
                    return (
                      <TableRow key={picking.id}>
                        <TableCell className="px-4 py-3">
                          <div className="flex min-w-0 flex-col gap-0.5">
                            <Link
                              to={`/preparacion/${picking.id}`}
                              className="font-mono font-medium hover:underline"
                            >
                              {picking.number}
                            </Link>
                            <span className="text-xs text-muted-foreground">
                              Pedido {picking.order_number} · {picking.warehouse_code} ·{" "}
                              {formatDateTime(picking.created_at)}
                            </span>
                          </div>
                        </TableCell>
                        <TableCell className="hidden max-w-56 truncate px-4 py-3 md:table-cell">
                          {picking.customer_name}
                        </TableCell>
                        <TableCell className="hidden px-4 py-3 font-mono text-sm lg:table-cell">
                          {picking.staging_location_code}
                        </TableCell>
                        <TableCell className="hidden px-4 py-3 sm:table-cell">
                          {picking.assigned_to?.full_name ?? (
                            <span className="text-muted-foreground">Sin asignar</span>
                          )}
                        </TableCell>
                        <TableCell className="px-4 py-3 text-sm tabular-nums">
                          {done}/{active.length}
                        </TableCell>
                        <TableCell className="px-4 py-3">
                          <PickingStatusBadge status={picking.status} />
                        </TableCell>
                      </TableRow>
                    )
                  })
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
