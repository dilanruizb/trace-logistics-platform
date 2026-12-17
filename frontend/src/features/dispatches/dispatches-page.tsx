import { Plus, Truck } from "lucide-react"
import { useState } from "react"
import { Link } from "react-router"

import { EmptyState, QueryError, TableSkeletonRows } from "@/components/data-states"
import { FilterSelect } from "@/components/filter-select"
import { PageHeader } from "@/components/page-header"
import { PaginationBar } from "@/components/pagination-bar"
import { SearchInput } from "@/components/search-input"
import { DispatchStatusBadge } from "@/components/shipment-badges"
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
import { useCarrierAccess, useCarrierOptions } from "@/features/carriers/use-carriers"
import { DispatchFormDialog } from "@/features/dispatches/dispatch-form-dialog"
import { useDispatches } from "@/features/dispatches/use-dispatches"
import { useAuth } from "@/features/auth/auth-context"
import { DateFilter } from "@/features/movements/date-filter"
import { useWarehouseAccess, useWarehouseOptions } from "@/features/warehouses/use-warehouses"
import { useListSearchParams } from "@/hooks/use-list-params"
import { usePageClamp } from "@/hooks/use-page-clamp"
import { optionsFrom } from "@/lib/catalog-labels"
import { enumFilter } from "@/lib/filters"
import { formatDateTime, pluralize } from "@/lib/format"
import { DISPATCH_STATUS_LABELS, formatWeight } from "@/lib/shipment-labels"
import { cn } from "@/lib/utils"
import { DISPATCH_STATUSES } from "@/types/shipments"

export const DISPATCHES_PAGE_SIZE = 20
const STATUS_OPTIONS = optionsFrom(DISPATCH_STATUS_LABELS, DISPATCH_STATUSES)

export function DispatchesPage() {
  const { hasPermission } = useAuth()
  const warehouseAccess = useWarehouseAccess()
  const carrierAccess = useCarrierAccess()
  const list = useListSearchParams([
    "situacion",
    "deposito",
    "transportista",
    "desde",
    "hasta",
  ] as const)
  const { update, filters } = list
  const [creating, setCreating] = useState(false)
  const warehouses = useWarehouseOptions({ enabled: warehouseAccess.canRead })
  const carriers = useCarrierOptions({ enabled: carrierAccess.canRead })
  const { data, error, isPending, isError, isFetching, isPlaceholderData, refetch } = useDispatches(
    {
      page: list.page,
      page_size: DISPATCHES_PAGE_SIZE,
      q: list.q || undefined,
      status: enumFilter(filters.situacion, DISPATCH_STATUSES),
      warehouse_id: filters.deposito || undefined,
      carrier_id: filters.transportista || undefined,
      date_from: filters.desde || undefined,
      date_to: filters.hasta || undefined,
    }
  )
  usePageClamp(data, isPlaceholderData, list.page, (page) => update({ page }))
  const items = data?.items ?? []

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Despachos"
        description="Salidas del depósito: agrupan envíos preparados de un transportista."
        actions={
          hasPermission("shipments.manage") ? (
            <Button onClick={() => setCreating(true)}>
              <Plus aria-hidden="true" />
              Nuevo despacho
            </Button>
          ) : undefined
        }
      />
      <Card className="gap-0 py-0">
        <CardHeader className="flex flex-col gap-3 border-b px-4 py-4 [.border-b]:pb-4">
          <div className="flex w-full flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
            <SearchInput
              label="Buscar despachos"
              placeholder="Número, patente o conductor…"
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
            {warehouseAccess.canRead && (
              <FilterSelect
                label="Filtrar por depósito"
                allLabel="Todos los depósitos"
                value={filters.deposito}
                options={warehouses.options}
                onChange={(deposito) => update({ filters: { deposito } })}
              />
            )}
            {carrierAccess.canRead && (
              <FilterSelect
                label="Filtrar por transportista"
                allLabel="Todos los transportistas"
                value={filters.transportista}
                options={carriers.options}
                onChange={(transportista) => update({ filters: { transportista } })}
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
              {pluralize(data.total, "despacho", "despachos")}
            </p>
          )}
        </CardHeader>
        <CardContent className="px-0">
          {isPending && (
            <span role="status" className="sr-only">
              Cargando despachos…
            </span>
          )}
          {isError ? (
            <div className="p-4">
              <QueryError
                title="No se pudieron cargar los despachos."
                error={error}
                onRetry={() => void refetch()}
                retrying={isFetching}
              />
            </div>
          ) : !isPending && items.length === 0 ? (
            <EmptyState
              icon={list.hasFilters ? undefined : Truck}
              title={
                list.hasFilters
                  ? "No hay despachos que coincidan con los filtros."
                  : "Todavía no hay despachos."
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
              aria-label="Despachos"
              aria-busy={isPending || isPlaceholderData}
              className={cn(isPlaceholderData && "opacity-60 transition-opacity")}
            >
              <TableHeader className="bg-muted/40">
                <TableRow className="hover:bg-transparent">
                  <TableHead className="px-4">Despacho</TableHead>
                  <TableHead className="hidden px-4 md:table-cell">Transportista</TableHead>
                  <TableHead className="hidden px-4 text-right sm:table-cell">Envíos</TableHead>
                  <TableHead className="hidden px-4 text-right lg:table-cell">Peso</TableHead>
                  <TableHead className="px-4">Estado</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {isPending ? (
                  <TableSkeletonRows columns={5} />
                ) : (
                  items.map((dispatch) => (
                    <TableRow key={dispatch.id}>
                      <TableCell className="px-4 py-3">
                        <div className="flex min-w-0 flex-col gap-0.5">
                          <Link
                            to={`/despachos/${dispatch.id}`}
                            className="font-mono font-medium hover:underline"
                          >
                            {dispatch.number}
                          </Link>
                          <span className="text-xs text-muted-foreground">
                            {dispatch.warehouse_code} ·{" "}
                            {formatDateTime(dispatch.dispatched_at ?? dispatch.created_at)}
                          </span>
                        </div>
                      </TableCell>
                      <TableCell className="hidden max-w-48 truncate px-4 py-3 md:table-cell">
                        {dispatch.carrier_name}
                      </TableCell>
                      <TableCell className="hidden px-4 py-3 text-right tabular-nums sm:table-cell">
                        {dispatch.shipments.length}
                      </TableCell>
                      <TableCell className="hidden px-4 py-3 text-right tabular-nums lg:table-cell">
                        {formatWeight(dispatch.total_weight_kg)}
                      </TableCell>
                      <TableCell className="px-4 py-3">
                        <DispatchStatusBadge status={dispatch.status} />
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
      <DispatchFormDialog open={creating} onOpenChange={setCreating} />
    </div>
  )
}
