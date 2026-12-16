import { History } from "lucide-react"
import { Link } from "react-router"

import { EmptyState, QueryError, TableSkeletonRows } from "@/components/data-states"
import { FilterSelect } from "@/components/filter-select"
import { MovementTypeBadge } from "@/components/inventory-badges"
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
import { useProductFilterOptions } from "@/features/inventory/inventory-filters"
import { useMovements } from "@/features/inventory/use-inventory"
import { useLocationOptions } from "@/features/locations/use-locations"
import { DateFilter } from "@/features/movements/date-filter"
import { MovementRoute } from "@/features/movements/movement-location"
import { useWarehouseAccess, useWarehouseOptions } from "@/features/warehouses/use-warehouses"
import { useListSearchParams } from "@/hooks/use-list-params"
import { usePageClamp } from "@/hooks/use-page-clamp"
import { optionsFrom } from "@/lib/catalog-labels"
import { formatDateTime, pluralize } from "@/lib/format"
import { MOVEMENT_TYPE_LABELS } from "@/lib/inventory-labels"
import { formatQuantity } from "@/lib/quantity"
import { cn } from "@/lib/utils"
import { MOVEMENT_TYPES, type MovementType } from "@/types/inventory"

export const MOVEMENTS_PAGE_SIZE = 25
const TYPE_OPTIONS = optionsFrom(MOVEMENT_TYPE_LABELS, MOVEMENT_TYPES)

export function MovementsPage() {
  const scope = useCustomerScope()
  const access = useWarehouseAccess()
  const list = useListSearchParams([
    "tipo",
    "cliente",
    "producto",
    "deposito",
    "ubicacion",
    "desde",
    "hasta",
    "ref_tipo",
    "ref_id",
  ] as const)
  const { update, filters } = list
  const customers = useCustomerOptions({ enabled: scope.canChooseCustomer })
  const warehouses = useWarehouseOptions({ enabled: access.canRead })
  const locations = useLocationOptions({
    warehouseId: filters.deposito || undefined,
    storableOnly: true,
    enabled: access.canRead,
  })
  const products = useProductFilterOptions(filters.cliente || undefined)
  const type = MOVEMENT_TYPES.includes(filters.tipo as MovementType)
    ? (filters.tipo as MovementType)
    : undefined

  const { data, error, isPending, isError, isFetching, isPlaceholderData, refetch } = useMovements({
    page: list.page,
    page_size: MOVEMENTS_PAGE_SIZE,
    movement_type: type,
    customer_id: filters.cliente || undefined,
    product_id: filters.producto || undefined,
    warehouse_id: filters.deposito || undefined,
    location_id: filters.ubicacion || undefined,
    date_from: filters.desde || undefined,
    date_to: filters.hasta || undefined,
    reference_type: filters.ref_tipo || undefined,
    reference_id: filters.ref_id || undefined,
  })
  usePageClamp(data, isPlaceholderData, list.page, (page) => update({ page }))
  const items = data?.items ?? []
  const columns = scope.isExternal ? 6 : 7

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Movimientos"
        description="Historial inmutable de ingresos, egresos, ajustes, cambios de ubicación y de estado."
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
            {scope.canChooseCustomer && (
              <FilterSelect
                label="Filtrar por cliente"
                allLabel="Todos los clientes"
                value={filters.cliente}
                options={customers.options}
                onChange={(cliente) => update({ filters: { cliente, producto: "" } })}
              />
            )}
            {products.enabled && (
              <FilterSelect
                label="Filtrar por producto"
                allLabel="Todos los productos"
                value={filters.producto}
                options={products.options}
                onChange={(producto) => update({ filters: { producto } })}
                className="sm:w-56"
              />
            )}
            {access.canRead && (
              <>
                <FilterSelect
                  label="Filtrar por depósito"
                  allLabel="Todos los depósitos"
                  value={filters.deposito}
                  options={warehouses.options}
                  onChange={(deposito) => update({ filters: { deposito, ubicacion: "" } })}
                />
                <FilterSelect
                  label="Filtrar por ubicación"
                  allLabel={filters.deposito ? "Todas las ubicaciones" : "Elegí un depósito"}
                  value={filters.ubicacion}
                  options={locations.options}
                  disabled={!filters.deposito}
                  onChange={(ubicacion) => update({ filters: { ubicacion } })}
                />
              </>
            )}
          </div>
          <div className="flex w-full flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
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
            <SearchInput
              label="Filtrar por tipo de referencia"
              placeholder="Tipo de referencia (p. ej. order)"
              value={filters.ref_tipo}
              onSearch={(ref_tipo) => update({ filters: { ref_tipo } })}
              className="sm:max-w-56"
            />
            <SearchInput
              label="Filtrar por identificador de referencia"
              placeholder="Identificador de referencia"
              value={filters.ref_id}
              onSearch={(ref_id) => update({ filters: { ref_id } })}
              className="sm:max-w-56"
            />
            {list.hasFilters && (
              <Button variant="ghost" size="sm" onClick={list.clearFilters}>
                Limpiar filtros
              </Button>
            )}
          </div>
          {data && (
            <p className="text-sm text-muted-foreground">
              {pluralize(data.total, "movimiento", "movimientos")}
            </p>
          )}
        </CardHeader>
        <CardContent className="px-0">
          {isPending && (
            <span role="status" className="sr-only">
              Cargando movimientos…
            </span>
          )}
          {isError ? (
            <div className="p-4">
              <QueryError
                title="No se pudieron cargar los movimientos."
                error={error}
                onRetry={() => void refetch()}
                retrying={isFetching}
              />
            </div>
          ) : !isPending && items.length === 0 ? (
            <EmptyState
              icon={list.hasFilters ? undefined : History}
              title={
                list.hasFilters
                  ? "No hay movimientos que coincidan con los filtros."
                  : "Todavía no hay movimientos registrados."
              }
            />
          ) : (
            <Table
              aria-label="Movimientos"
              aria-busy={isPending || isPlaceholderData}
              className={cn(isPlaceholderData && "opacity-60 transition-opacity")}
            >
              <TableHeader className="bg-muted/40">
                <TableRow className="hover:bg-transparent">
                  <TableHead className="px-4">Movimiento</TableHead>
                  <TableHead className="px-4">Producto</TableHead>
                  {!scope.isExternal && (
                    <TableHead className="hidden px-4 xl:table-cell">Cliente</TableHead>
                  )}
                  <TableHead className="px-4 text-right">Cantidad</TableHead>
                  <TableHead className="hidden px-4 md:table-cell">Origen → destino</TableHead>
                  <TableHead className="hidden px-4 lg:table-cell">Referencia</TableHead>
                  <TableHead className="hidden px-4 sm:table-cell">Fecha</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {isPending ? (
                  <TableSkeletonRows columns={columns} />
                ) : (
                  items.map((movement) => (
                    <TableRow key={movement.id}>
                      <TableCell className="px-4 py-3">
                        <div className="flex flex-col gap-1">
                          <Link
                            to={`/movimientos/${movement.id}`}
                            className="font-mono text-sm font-medium hover:underline"
                          >
                            {movement.number}
                          </Link>
                          <div className="flex flex-wrap items-center gap-1">
                            <MovementTypeBadge type={movement.movement_type} />
                            {movement.reversed_by_movement_id && (
                              <ToneBadge tone="neutral">Revertido</ToneBadge>
                            )}
                          </div>
                        </div>
                      </TableCell>
                      <TableCell className="px-4 py-3">
                        <div className="flex min-w-0 flex-col gap-0.5">
                          <span className="max-w-56 truncate">{movement.product_name}</span>
                          <span className="font-mono text-xs text-muted-foreground">
                            {movement.product_sku}
                            {movement.lot_code && ` · Lote ${movement.lot_code}`}
                            {movement.serial_number && ` · Serie ${movement.serial_number}`}
                          </span>
                        </div>
                      </TableCell>
                      {!scope.isExternal && (
                        <TableCell className="hidden max-w-48 truncate px-4 py-3 xl:table-cell">
                          {movement.customer_name}
                        </TableCell>
                      )}
                      <TableCell className="px-4 py-3 text-right tabular-nums">
                        {formatQuantity(movement.quantity)}
                      </TableCell>
                      <TableCell className="hidden px-4 py-3 md:table-cell">
                        <MovementRoute movement={movement} />
                      </TableCell>
                      <TableCell className="hidden px-4 py-3 font-mono text-xs lg:table-cell">
                        {movement.reference_number ?? movement.reference_type ?? "—"}
                      </TableCell>
                      <TableCell className="hidden px-4 py-3 text-sm whitespace-nowrap text-muted-foreground sm:table-cell">
                        {formatDateTime(movement.created_at)}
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
