import { Truck } from "lucide-react"
import { Link } from "react-router"

import { EmptyState, QueryError, TableSkeletonRows } from "@/components/data-states"
import { FilterSelect } from "@/components/filter-select"
import { PageHeader } from "@/components/page-header"
import { PaginationBar } from "@/components/pagination-bar"
import { SearchInput } from "@/components/search-input"
import { ShipmentStatusBadge } from "@/components/shipment-badges"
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
import { useCustomerOptions, useCustomerScope } from "@/features/customers/use-customers"
import { DateFilter } from "@/features/movements/date-filter"
import { useShipments } from "@/features/shipments/use-shipments"
import { useWarehouseAccess, useWarehouseOptions } from "@/features/warehouses/use-warehouses"
import { useListSearchParams } from "@/hooks/use-list-params"
import { usePageClamp } from "@/hooks/use-page-clamp"
import { optionsFrom } from "@/lib/catalog-labels"
import { enumFilter } from "@/lib/filters"
import { formatDateTime, pluralize } from "@/lib/format"
import { SHIPMENT_STATUS_LABELS, formatWeight } from "@/lib/shipment-labels"
import { cn } from "@/lib/utils"
import { SHIPMENT_STATUSES } from "@/types/shipments"
import { TrackingSearchForm } from "@/features/shipments/tracking-search-form"

export const SHIPMENTS_PAGE_SIZE = 20
const STATUS_OPTIONS = optionsFrom(SHIPMENT_STATUS_LABELS, SHIPMENT_STATUSES)

export function ShipmentsPage() {
  const scope = useCustomerScope()
  const warehouseAccess = useWarehouseAccess()
  const carrierAccess = useCarrierAccess()
  const list = useListSearchParams([
    "situacion",
    "cliente",
    "deposito",
    "transportista",
    "pedido",
    "desde",
    "hasta",
  ] as const)
  const { update, filters } = list
  const customers = useCustomerOptions({ enabled: scope.canChooseCustomer })
  const warehouses = useWarehouseOptions({ enabled: warehouseAccess.canRead })
  const carriers = useCarrierOptions({ enabled: carrierAccess.canRead })

  const { data, error, isPending, isError, isFetching, isPlaceholderData, refetch } = useShipments({
    page: list.page,
    page_size: SHIPMENTS_PAGE_SIZE,
    q: list.q || undefined,
    status: enumFilter(filters.situacion, SHIPMENT_STATUSES),
    customer_id: filters.cliente || undefined,
    warehouse_id: filters.deposito || undefined,
    carrier_id: filters.transportista || undefined,
    order_id: filters.pedido || undefined,
    date_from: filters.desde || undefined,
    date_to: filters.hasta || undefined,
  })
  usePageClamp(data, isPlaceholderData, list.page, (page) => update({ page }))
  const items = data?.items ?? []
  const showCustomer = !scope.isExternal || scope.canChooseCustomer

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Envíos"
        description="Envíos de los pedidos: paquetes, transportista y seguimiento hasta el destino."
        actions={<TrackingSearchForm />}
      />
      <Card className="gap-0 py-0">
        <CardHeader className="flex flex-col gap-3 border-b px-4 py-4 [.border-b]:pb-4">
          <div className="flex w-full flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
            <SearchInput
              label="Buscar envíos"
              placeholder="Número, seguimiento, referencia o destinatario…"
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
          {filters.pedido && (
            <p className="text-sm text-muted-foreground">
              Filtrado por un pedido.{" "}
              <button
                type="button"
                className="underline"
                onClick={() => update({ filters: { pedido: "" } })}
              >
                Quitar filtro
              </button>
            </p>
          )}
          {data && (
            <p className="text-sm text-muted-foreground">
              {pluralize(data.total, "envío", "envíos")}
            </p>
          )}
        </CardHeader>
        <CardContent className="px-0">
          {isPending && (
            <span role="status" className="sr-only">
              Cargando envíos…
            </span>
          )}
          {isError ? (
            <div className="p-4">
              <QueryError
                title="No se pudieron cargar los envíos."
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
                  ? "No hay envíos que coincidan con los filtros."
                  : "Todavía no hay envíos."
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
              aria-label="Envíos"
              aria-busy={isPending || isPlaceholderData}
              className={cn(isPlaceholderData && "opacity-60 transition-opacity")}
            >
              <TableHeader className="bg-muted/40">
                <TableRow className="hover:bg-transparent">
                  <TableHead className="px-4">Envío</TableHead>
                  {showCustomer && (
                    <TableHead className="hidden px-4 md:table-cell">Cliente</TableHead>
                  )}
                  <TableHead className="hidden px-4 lg:table-cell">Destinatario</TableHead>
                  <TableHead className="hidden px-4 lg:table-cell">Transportista</TableHead>
                  <TableHead className="hidden px-4 text-right sm:table-cell">Paquetes</TableHead>
                  <TableHead className="px-4">Estado</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {isPending ? (
                  <TableSkeletonRows columns={showCustomer ? 6 : 5} />
                ) : (
                  items.map((shipment) => (
                    <TableRow key={shipment.id}>
                      <TableCell className="px-4 py-3">
                        <div className="flex min-w-0 flex-col gap-0.5">
                          <Link
                            to={`/envios/${shipment.id}`}
                            className="font-mono font-medium hover:underline"
                          >
                            {shipment.number}
                          </Link>
                          <span className="font-mono text-xs text-muted-foreground">
                            {shipment.tracking_code} · Pedido {shipment.order_number}
                          </span>
                          <span className="text-xs text-muted-foreground">
                            {formatDateTime(shipment.created_at)}
                          </span>
                        </div>
                      </TableCell>
                      {showCustomer && (
                        <TableCell className="hidden max-w-48 truncate px-4 py-3 md:table-cell">
                          {shipment.customer_name}
                        </TableCell>
                      )}
                      <TableCell className="hidden max-w-48 truncate px-4 py-3 lg:table-cell">
                        {shipment.destination?.recipient_name ?? "—"}
                      </TableCell>
                      <TableCell className="hidden max-w-40 truncate px-4 py-3 lg:table-cell">
                        {shipment.carrier_name ?? (
                          <span className="text-muted-foreground">Sin asignar</span>
                        )}
                      </TableCell>
                      <TableCell className="hidden px-4 py-3 text-right text-sm tabular-nums sm:table-cell">
                        {shipment.packages_count} · {formatWeight(shipment.total_weight_kg)}
                      </TableCell>
                      <TableCell className="px-4 py-3">
                        <ShipmentStatusBadge status={shipment.status} />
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
