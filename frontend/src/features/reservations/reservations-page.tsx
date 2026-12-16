import { BookmarkCheck, Plus } from "lucide-react"
import { useState } from "react"
import { Link, useNavigate } from "react-router"

import { EmptyState, QueryError, TableSkeletonRows } from "@/components/data-states"
import { FilterSelect } from "@/components/filter-select"
import { ReservationStatusBadge } from "@/components/inventory-badges"
import { PageHeader } from "@/components/page-header"
import { PaginationBar } from "@/components/pagination-bar"
import { SearchInput } from "@/components/search-input"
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
import { useProductFilterOptions } from "@/features/inventory/inventory-filters"
import { ReservationFormDialog } from "@/features/reservations/reservation-form-dialog"
import { useReservations } from "@/features/reservations/use-reservations"
import { useWarehouseAccess, useWarehouseOptions } from "@/features/warehouses/use-warehouses"
import { useListSearchParams } from "@/hooks/use-list-params"
import { usePageClamp } from "@/hooks/use-page-clamp"
import { optionsFrom } from "@/lib/catalog-labels"
import { pluralize } from "@/lib/format"
import { RESERVATION_STATUS_LABELS } from "@/lib/inventory-labels"
import { formatQuantity } from "@/lib/quantity"
import { cn } from "@/lib/utils"
import { RESERVATION_STATUSES, type ReservationStatus } from "@/types/reservations"

export const RESERVATIONS_PAGE_SIZE = 20
const STATUS_OPTIONS = optionsFrom(RESERVATION_STATUS_LABELS, RESERVATION_STATUSES)

export function ReservationsPage() {
  const navigate = useNavigate()
  const { hasPermission } = useAuth()
  const scope = useCustomerScope()
  const access = useWarehouseAccess()
  const list = useListSearchParams([
    "cliente",
    "deposito",
    "producto",
    "situacion",
    "ref_tipo",
  ] as const)
  const { update, filters } = list
  const customers = useCustomerOptions({ enabled: scope.canChooseCustomer })
  const warehouses = useWarehouseOptions({ enabled: access.canRead })
  const products = useProductFilterOptions(filters.cliente || undefined)
  const status = RESERVATION_STATUSES.includes(filters.situacion as ReservationStatus)
    ? (filters.situacion as ReservationStatus)
    : undefined
  const { data, error, isPending, isError, isFetching, isPlaceholderData, refetch } =
    useReservations({
      page: list.page,
      page_size: RESERVATIONS_PAGE_SIZE,
      customer_id: filters.cliente || undefined,
      warehouse_id: filters.deposito || undefined,
      product_id: filters.producto || undefined,
      status,
      reference_type: filters.ref_tipo || undefined,
      reference_id: list.q || undefined,
    })
  const [creating, setCreating] = useState(false)
  usePageClamp(data, isPlaceholderData, list.page, (page) => update({ page }))
  const canCreate = !scope.isExternal && access.canRead && hasPermission("inventory.reserve")
  const items = data?.items ?? []

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Reservas"
        description="Existencia apartada para pedidos u otras referencias, asignada por vencimiento."
        actions={
          canCreate && (
            <Button onClick={() => setCreating(true)}>
              <Plus aria-hidden="true" />
              Nueva reserva
            </Button>
          )
        }
      />
      <Card className="gap-0 py-0">
        <CardHeader className="flex flex-col gap-3 border-b px-4 py-4 [.border-b]:pb-4">
          <div className="flex w-full flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
            <SearchInput
              label="Buscar por referencia"
              placeholder="Identificador de referencia…"
              value={list.q}
              onSearch={(q) => update({ q })}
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
            {access.canRead && (
              <FilterSelect
                label="Filtrar por depósito"
                allLabel="Todos los depósitos"
                value={filters.deposito}
                options={warehouses.options}
                onChange={(deposito) => update({ filters: { deposito } })}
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
            <FilterSelect
              label="Filtrar por estado"
              allLabel="Todos los estados"
              value={filters.situacion}
              options={STATUS_OPTIONS}
              onChange={(situacion) => update({ filters: { situacion } })}
            />
            <SearchInput
              label="Filtrar por tipo de referencia"
              placeholder="Tipo de referencia (p. ej. order)"
              value={filters.ref_tipo}
              onSearch={(ref_tipo) => update({ filters: { ref_tipo } })}
              className="sm:max-w-56"
            />
          </div>
          {data && (
            <p className="text-sm text-muted-foreground">
              {pluralize(data.total, "reserva", "reservas")}
            </p>
          )}
        </CardHeader>
        <CardContent className="px-0">
          {isPending && (
            <span role="status" className="sr-only">
              Cargando reservas…
            </span>
          )}
          {isError ? (
            <div className="p-4">
              <QueryError
                title="No se pudieron cargar las reservas."
                error={error}
                onRetry={() => void refetch()}
                retrying={isFetching}
              />
            </div>
          ) : !isPending && items.length === 0 ? (
            <EmptyState
              icon={list.hasFilters ? undefined : BookmarkCheck}
              title={
                list.hasFilters
                  ? "No hay reservas que coincidan con los filtros."
                  : "Todavía no hay reservas registradas."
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
              aria-label="Reservas"
              aria-busy={isPending || isPlaceholderData}
              className={cn(isPlaceholderData && "opacity-60 transition-opacity")}
            >
              <TableHeader className="bg-muted/40">
                <TableRow className="hover:bg-transparent">
                  <TableHead className="px-4">Reserva</TableHead>
                  <TableHead className="px-4">Producto</TableHead>
                  {!scope.isExternal && (
                    <TableHead className="hidden px-4 lg:table-cell">Cliente</TableHead>
                  )}
                  <TableHead className="hidden px-4 sm:table-cell">Depósito</TableHead>
                  <TableHead className="px-4 text-right">Cantidad</TableHead>
                  <TableHead className="hidden px-4 md:table-cell">Referencia</TableHead>
                  <TableHead className="px-4">Estado</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {isPending ? (
                  <TableSkeletonRows columns={scope.isExternal ? 6 : 7} />
                ) : (
                  items.map((reservation) => (
                    <TableRow key={reservation.id}>
                      <TableCell className="px-4 py-3">
                        <Link
                          to={`/reservas/${reservation.id}`}
                          className="font-mono font-medium hover:underline"
                        >
                          {reservation.number}
                        </Link>
                      </TableCell>
                      <TableCell className="px-4 py-3">
                        <div className="flex min-w-0 flex-col gap-0.5">
                          <span className="max-w-56 truncate">{reservation.product_name}</span>
                          <span className="font-mono text-xs text-muted-foreground">
                            {reservation.product_sku}
                            {reservation.lot_code && ` · Lote ${reservation.lot_code}`}
                          </span>
                        </div>
                      </TableCell>
                      {!scope.isExternal && (
                        <TableCell className="hidden max-w-48 truncate px-4 py-3 lg:table-cell">
                          {reservation.customer_name}
                        </TableCell>
                      )}
                      <TableCell className="hidden px-4 py-3 font-mono text-sm sm:table-cell">
                        {reservation.warehouse_code}
                      </TableCell>
                      <TableCell className="px-4 py-3 text-right tabular-nums">
                        {formatQuantity(reservation.quantity)}
                      </TableCell>
                      <TableCell className="hidden px-4 py-3 font-mono text-xs md:table-cell">
                        {reservation.reference_type} · {reservation.reference_id}
                      </TableCell>
                      <TableCell className="px-4 py-3">
                        <ReservationStatusBadge status={reservation.status} />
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
      <ReservationFormDialog
        open={creating}
        onOpenChange={setCreating}
        onSaved={(reservation) => void navigate(`/reservas/${reservation.id}`)}
      />
    </div>
  )
}
