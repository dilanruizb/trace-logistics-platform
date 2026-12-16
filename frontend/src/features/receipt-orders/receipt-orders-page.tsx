import { PackageCheck, Plus } from "lucide-react"
import { Link } from "react-router"

import { EmptyState, QueryError, TableSkeletonRows } from "@/components/data-states"
import { FilterSelect } from "@/components/filter-select"
import { ReceiptOrderStatusBadge } from "@/components/inventory-badges"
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
import { useAuth } from "@/features/auth/auth-context"
import { useCustomerOptions, useCustomerScope } from "@/features/customers/use-customers"
import { useReceiptOrders } from "@/features/receipt-orders/use-receipt-orders"
import { useWarehouseAccess, useWarehouseOptions } from "@/features/warehouses/use-warehouses"
import { useListSearchParams } from "@/hooks/use-list-params"
import { usePageClamp } from "@/hooks/use-page-clamp"
import { formatPlainDate, optionsFrom } from "@/lib/catalog-labels"
import { pluralize } from "@/lib/format"
import { RECEIPT_ORDER_STATUS_LABELS } from "@/lib/inventory-labels"
import { cn } from "@/lib/utils"
import { RECEIPT_ORDER_STATUSES, type ReceiptOrderStatus } from "@/types/receipts"

export const RECEIPT_ORDERS_PAGE_SIZE = 20
const STATUS_OPTIONS = optionsFrom(RECEIPT_ORDER_STATUS_LABELS, RECEIPT_ORDER_STATUSES)

export function ReceiptOrdersPage() {
  const { hasPermission } = useAuth()
  const scope = useCustomerScope()
  const access = useWarehouseAccess()
  const list = useListSearchParams(["cliente", "deposito", "situacion"] as const)
  const { update, filters } = list
  const customers = useCustomerOptions({ enabled: scope.canChooseCustomer })
  const warehouses = useWarehouseOptions({ enabled: access.canRead })
  const status = RECEIPT_ORDER_STATUSES.includes(filters.situacion as ReceiptOrderStatus)
    ? (filters.situacion as ReceiptOrderStatus)
    : undefined

  const { data, error, isPending, isError, isFetching, isPlaceholderData, refetch } =
    useReceiptOrders({
      page: list.page,
      page_size: RECEIPT_ORDERS_PAGE_SIZE,
      q: list.q || undefined,
      customer_id: filters.cliente || undefined,
      warehouse_id: filters.deposito || undefined,
      status,
    })
  usePageClamp(data, isPlaceholderData, list.page, (page) => update({ page }))

  // Crear una orden exige elegir un depósito: solo usuarios que pueden consultarlos.
  const canCreate = hasPermission("receipts.create") && access.canRead
  const items = data?.items ?? []

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Órdenes de recepción"
        description="Mercadería esperada de proveedores, con su avance de recepción."
        actions={
          canCreate && (
            <Button asChild>
              <Link to="/ordenes-recepcion/nueva">
                <Plus aria-hidden="true" />
                Nueva orden
              </Link>
            </Button>
          )
        }
      />
      <Card className="gap-0 py-0">
        <CardHeader className="flex flex-col gap-3 border-b px-4 py-4 [.border-b]:pb-4">
          <div className="flex w-full flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
            <SearchInput
              label="Buscar órdenes"
              placeholder="Número, proveedor o referencia…"
              value={list.q}
              onSearch={(q) => update({ q })}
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
            <FilterSelect
              label="Filtrar por estado"
              allLabel="Todos los estados"
              value={filters.situacion}
              options={STATUS_OPTIONS}
              onChange={(situacion) => update({ filters: { situacion } })}
            />
          </div>
          {data && (
            <p className="text-sm text-muted-foreground">
              {pluralize(data.total, "orden", "órdenes")}
            </p>
          )}
        </CardHeader>
        <CardContent className="px-0">
          {isPending && (
            <span role="status" className="sr-only">
              Cargando órdenes de recepción…
            </span>
          )}
          {isError ? (
            <div className="p-4">
              <QueryError
                title="No se pudieron cargar las órdenes de recepción."
                error={error}
                onRetry={() => void refetch()}
                retrying={isFetching}
              />
            </div>
          ) : !isPending && items.length === 0 ? (
            <EmptyState
              icon={list.hasFilters ? undefined : PackageCheck}
              title={
                list.hasFilters
                  ? "No hay órdenes que coincidan con los filtros."
                  : "Todavía no hay órdenes de recepción."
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
              aria-label="Órdenes de recepción"
              aria-busy={isPending || isPlaceholderData}
              className={cn(isPlaceholderData && "opacity-60 transition-opacity")}
            >
              <TableHeader className="bg-muted/40">
                <TableRow className="hover:bg-transparent">
                  <TableHead className="px-4">Orden</TableHead>
                  <TableHead className="hidden px-4 md:table-cell">Cliente</TableHead>
                  <TableHead className="hidden px-4 sm:table-cell">Depósito</TableHead>
                  <TableHead className="hidden px-4 lg:table-cell">Fecha esperada</TableHead>
                  <TableHead className="px-4">Estado</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {isPending ? (
                  <TableSkeletonRows columns={5} />
                ) : (
                  items.map((order) => (
                    <TableRow key={order.id}>
                      <TableCell className="px-4 py-3">
                        <div className="flex min-w-0 flex-col gap-0.5">
                          <Link
                            to={`/ordenes-recepcion/${order.id}`}
                            className="font-mono font-medium hover:underline"
                          >
                            {order.number}
                          </Link>
                          <span className="max-w-72 truncate text-xs text-muted-foreground">
                            {order.supplier_name}
                            {order.supplier_reference && ` · ${order.supplier_reference}`}
                          </span>
                        </div>
                      </TableCell>
                      <TableCell className="hidden max-w-56 truncate px-4 py-3 md:table-cell">
                        {order.customer_name}
                      </TableCell>
                      <TableCell className="hidden px-4 py-3 font-mono text-sm sm:table-cell">
                        {order.warehouse_code}
                      </TableCell>
                      <TableCell className="hidden px-4 py-3 text-muted-foreground lg:table-cell">
                        {formatPlainDate(order.expected_date)}
                      </TableCell>
                      <TableCell className="px-4 py-3">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <ReceiptOrderStatusBadge status={order.status} />
                          {order.open_discrepancies_count > 0 && (
                            <ToneBadge tone="warning">
                              {pluralize(
                                order.open_discrepancies_count,
                                "discrepancia",
                                "discrepancias"
                              )}
                            </ToneBadge>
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
