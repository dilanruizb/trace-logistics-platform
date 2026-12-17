import { Boxes } from "lucide-react"
import { useState } from "react"
import { Link } from "react-router"

import { EmptyState, QueryError, TableSkeletonRows } from "@/components/data-states"
import { FilterSelect } from "@/components/filter-select"
import { StockStatusBadge } from "@/components/inventory-badges"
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
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { useCustomerOptions, useCustomerScope } from "@/features/customers/use-customers"
import { BalanceActions } from "@/features/inventory/balance-actions"
import {
  BalanceOperationDialog,
  type BalanceOperationRequest,
} from "@/features/inventory/balance-operation-dialog"
import { useProductFilterOptions } from "@/features/inventory/inventory-filters"
import { useBalanceOperations } from "@/features/inventory/use-balance-operations"
import { useBalances, useInventorySummary } from "@/features/inventory/use-inventory"
import { useLocationOptions } from "@/features/locations/use-locations"
import { useWarehouseAccess, useWarehouseOptions } from "@/features/warehouses/use-warehouses"
import { useListSearchParams } from "@/hooks/use-list-params"
import { usePageClamp } from "@/hooks/use-page-clamp"
import { formatPlainDate, optionsFrom } from "@/lib/catalog-labels"
import { STOCK_STATUS_LABELS } from "@/lib/inventory-labels"
import { formatQuantity } from "@/lib/quantity"
import { cn } from "@/lib/utils"
import { STOCK_STATUSES, type StockStatus } from "@/types/inventory"

export const INVENTORY_PAGE_SIZE = 20
const STATUS_OPTIONS = optionsFrom(STOCK_STATUS_LABELS, STOCK_STATUSES)
const ZERO_OPTIONS = [{ value: "si", label: "Incluir saldos en cero" }]
const FILTER_KEYS = [
  "vista",
  "cliente",
  "deposito",
  "producto",
  "ubicacion",
  "situacion",
  "ceros",
] as const

type InventoryList = ReturnType<typeof useListSearchParams<(typeof FILTER_KEYS)[number]>>

function Pagination({
  data,
  isFetching,
  onPage,
}: {
  data: { page: number; pages: number; page_size: number; total: number }
  isFetching: boolean
  onPage: (page: number) => void
}) {
  return (
    <CardFooter className="border-t px-4 py-3 [.border-t]:pt-3">
      <div className="w-full">
        <PaginationBar
          page={data.page}
          pages={data.pages}
          pageSize={data.page_size}
          total={data.total}
          onPageChange={onPage}
          disabled={isFetching}
        />
      </div>
    </CardFooter>
  )
}

function SummaryView({
  list,
  showCustomer,
  canFilterWarehouse,
}: {
  list: InventoryList
  showCustomer: boolean
  canFilterWarehouse: boolean
}) {
  const { update, filters } = list
  const { data, error, isPending, isError, isFetching, isPlaceholderData, refetch } =
    useInventorySummary({
      page: list.page,
      page_size: INVENTORY_PAGE_SIZE,
      q: list.q || undefined,
      customer_id: filters.cliente || undefined,
      warehouse_id: filters.deposito || undefined,
      product_id: filters.producto || undefined,
    })
  usePageClamp(data, isPlaceholderData, list.page, (page) => update({ page }))
  const items = data?.items ?? []

  return (
    <>
      <CardContent className="px-0">
        {isPending && (
          <span role="status" className="sr-only">
            Cargando resumen de inventario…
          </span>
        )}
        {isError ? (
          <div className="p-4">
            <QueryError
              title="No se pudo cargar el resumen de inventario."
              error={error}
              onRetry={() => void refetch()}
              retrying={isFetching}
            />
          </div>
        ) : !isPending && items.length === 0 ? (
          <EmptyState
            icon={list.hasFilters ? undefined : Boxes}
            title={
              list.hasFilters
                ? "No hay existencias que coincidan con los filtros."
                : "Todavía no hay existencias registradas."
            }
          />
        ) : (
          <Table
            aria-label="Resumen de inventario"
            aria-busy={isPending || isPlaceholderData}
            className={cn(isPlaceholderData && "opacity-60 transition-opacity")}
          >
            <TableHeader className="bg-muted/40">
              <TableRow className="hover:bg-transparent">
                <TableHead className="px-4">Producto</TableHead>
                {showCustomer && (
                  <TableHead className="hidden px-4 lg:table-cell">Cliente</TableHead>
                )}
                <TableHead className="px-4">Depósito</TableHead>
                <TableHead className="px-4 text-right">Física</TableHead>
                <TableHead className="px-4 text-right">Disponible</TableHead>
                <TableHead className="hidden px-4 text-right md:table-cell">Reservada</TableHead>
                <TableHead className="hidden px-4 text-right md:table-cell">Bloqueada</TableHead>
                <TableHead className="hidden px-4 text-right lg:table-cell">Inspección</TableHead>
                <TableHead className="hidden px-4 text-right lg:table-cell">Tránsito</TableHead>
                <TableHead className="hidden px-4 text-right xl:table-cell">
                  Despachado sin entregar
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {isPending ? (
                <TableSkeletonRows columns={showCustomer ? 10 : 9} />
              ) : (
                items.map((row) => (
                  <TableRow key={`${row.customer_id}-${row.product_id}-${row.warehouse_id}`}>
                    <TableCell className="px-4 py-3">
                      <div className="flex min-w-0 flex-col gap-0.5">
                        <button
                          type="button"
                          title="Ver saldos detallados"
                          className="max-w-72 truncate text-left font-medium hover:underline"
                          onClick={() =>
                            update({
                              filters: {
                                vista: "saldos",
                                cliente: showCustomer ? row.customer_id : "",
                                producto: row.product_id,
                                deposito: canFilterWarehouse ? row.warehouse_id : "",
                              },
                            })
                          }
                        >
                          {row.product_name}
                        </button>
                        <span className="font-mono text-xs text-muted-foreground">
                          {row.product_sku} · {row.unit_of_measure}
                        </span>
                      </div>
                    </TableCell>
                    {showCustomer && (
                      <TableCell className="hidden max-w-48 truncate px-4 py-3 lg:table-cell">
                        {row.customer_name}
                      </TableCell>
                    )}
                    <TableCell className="px-4 py-3 font-mono text-sm">
                      {row.warehouse_code}
                    </TableCell>
                    <TableCell className="px-4 py-3 text-right font-medium tabular-nums">
                      {formatQuantity(row.physical_quantity)}
                    </TableCell>
                    <TableCell className="px-4 py-3 text-right tabular-nums">
                      {formatQuantity(row.available_quantity)}
                    </TableCell>
                    <TableCell className="hidden px-4 py-3 text-right tabular-nums md:table-cell">
                      {formatQuantity(row.reserved_quantity)}
                    </TableCell>
                    <TableCell className="hidden px-4 py-3 text-right tabular-nums md:table-cell">
                      {formatQuantity(row.blocked_quantity)}
                    </TableCell>
                    <TableCell className="hidden px-4 py-3 text-right tabular-nums lg:table-cell">
                      {formatQuantity(row.inspection_quantity)}
                    </TableCell>
                    <TableCell className="hidden px-4 py-3 text-right tabular-nums lg:table-cell">
                      {formatQuantity(row.in_transit_quantity)}
                    </TableCell>
                    <TableCell className="hidden px-4 py-3 text-right tabular-nums xl:table-cell">
                      {formatQuantity(row.outbound_in_transit_quantity)}
                    </TableCell>
                  </TableRow>
                ))
              )}
            </TableBody>
          </Table>
        )}
      </CardContent>
      {data && !isError && data.total > 0 && (
        <Pagination data={data} isFetching={isFetching} onPage={(page) => update({ page })} />
      )}
    </>
  )
}

function BalancesView({ list, showCustomer }: { list: InventoryList; showCustomer: boolean }) {
  const { update, filters } = list
  const operations = useBalanceOperations()
  const [operation, setOperation] = useState<BalanceOperationRequest | null>(null)
  const status = STOCK_STATUSES.includes(filters.situacion as StockStatus)
    ? (filters.situacion as StockStatus)
    : undefined
  const { data, error, isPending, isError, isFetching, isPlaceholderData, refetch } = useBalances({
    page: list.page,
    page_size: INVENTORY_PAGE_SIZE,
    q: list.q || undefined,
    customer_id: filters.cliente || undefined,
    warehouse_id: filters.deposito || undefined,
    product_id: filters.producto || undefined,
    location_id: filters.ubicacion || undefined,
    stock_status: status,
    include_zero: filters.ceros === "si" ? true : undefined,
  })
  usePageClamp(data, isPlaceholderData, list.page, (page) => update({ page }))
  const items = data?.items ?? []
  const columns = 7 + (showCustomer ? 1 : 0) + (operations.any ? 1 : 0)

  return (
    <>
      <CardContent className="px-0">
        {isPending && (
          <span role="status" className="sr-only">
            Cargando saldos…
          </span>
        )}
        {isError ? (
          <div className="p-4">
            <QueryError
              title="No se pudieron cargar los saldos."
              error={error}
              onRetry={() => void refetch()}
              retrying={isFetching}
            />
          </div>
        ) : !isPending && items.length === 0 ? (
          <EmptyState
            icon={list.hasFilters ? undefined : Boxes}
            title={
              list.hasFilters
                ? "No hay saldos que coincidan con los filtros."
                : "Todavía no hay saldos registrados."
            }
          />
        ) : (
          <Table
            aria-label="Saldos de inventario"
            aria-busy={isPending || isPlaceholderData}
            className={cn(isPlaceholderData && "opacity-60 transition-opacity")}
          >
            <TableHeader className="bg-muted/40">
              <TableRow className="hover:bg-transparent">
                <TableHead className="px-4">Producto</TableHead>
                {showCustomer && (
                  <TableHead className="hidden px-4 xl:table-cell">Cliente</TableHead>
                )}
                <TableHead className="px-4">Ubicación</TableHead>
                <TableHead className="hidden px-4 md:table-cell">Lote / serie</TableHead>
                <TableHead className="px-4">Estado</TableHead>
                <TableHead className="px-4 text-right">Cantidad</TableHead>
                <TableHead className="hidden px-4 text-right sm:table-cell">Reservada</TableHead>
                <TableHead className="hidden px-4 text-right sm:table-cell">Disponible</TableHead>
                {operations.any && (
                  <TableHead className="px-4">
                    <span className="sr-only">Operaciones</span>
                  </TableHead>
                )}
              </TableRow>
            </TableHeader>
            <TableBody>
              {isPending ? (
                <TableSkeletonRows columns={columns} />
              ) : (
                items.map((balance) => (
                  <TableRow key={balance.id}>
                    <TableCell className="px-4 py-3">
                      <div className="flex min-w-0 flex-col gap-0.5">
                        <span className="max-w-64 truncate font-medium">
                          {balance.product_name}
                        </span>
                        <span className="font-mono text-xs text-muted-foreground">
                          {balance.product_sku} · {balance.unit_of_measure}
                        </span>
                      </div>
                    </TableCell>
                    {showCustomer && (
                      <TableCell className="hidden max-w-48 truncate px-4 py-3 xl:table-cell">
                        {balance.customer_name}
                      </TableCell>
                    )}
                    <TableCell className="px-4 py-3 font-mono text-sm">
                      {balance.location_code}
                    </TableCell>
                    <TableCell className="hidden px-4 py-3 text-sm md:table-cell">
                      {balance.lot_code ? (
                        <div className="flex flex-col gap-0.5">
                          <span className="font-mono">{balance.lot_code}</span>
                          {balance.lot_expires_on && (
                            <span className="text-xs text-muted-foreground">
                              Vence {formatPlainDate(balance.lot_expires_on)}
                            </span>
                          )}
                        </div>
                      ) : balance.serial_number ? (
                        <span className="font-mono">{balance.serial_number}</span>
                      ) : (
                        <span className="text-muted-foreground">—</span>
                      )}
                    </TableCell>
                    <TableCell className="px-4 py-3">
                      <StockStatusBadge status={balance.stock_status} />
                    </TableCell>
                    <TableCell className="px-4 py-3 text-right font-medium tabular-nums">
                      {formatQuantity(balance.quantity)}
                    </TableCell>
                    <TableCell className="hidden px-4 py-3 text-right tabular-nums sm:table-cell">
                      {formatQuantity(balance.reserved_quantity)}
                    </TableCell>
                    <TableCell className="hidden px-4 py-3 text-right tabular-nums sm:table-cell">
                      {formatQuantity(balance.available_quantity)}
                    </TableCell>
                    {operations.any && (
                      <TableCell className="px-4 py-3 text-right">
                        <BalanceActions
                          balance={balance}
                          kinds={operations.available(balance)}
                          onSelect={(kind, target) => setOperation({ kind, balance: target })}
                        />
                      </TableCell>
                    )}
                  </TableRow>
                ))
              )}
            </TableBody>
          </Table>
        )}
      </CardContent>
      {data && !isError && data.total > 0 && (
        <Pagination data={data} isFetching={isFetching} onPage={(page) => update({ page })} />
      )}
      <BalanceOperationDialog request={operation} onClose={() => setOperation(null)} />
    </>
  )
}

export function InventoryPage() {
  const scope = useCustomerScope()
  const access = useWarehouseAccess()
  const list = useListSearchParams(FILTER_KEYS)
  const { update, filters } = list
  const view = filters.vista === "saldos" ? "saldos" : "resumen"
  const customers = useCustomerOptions({ enabled: scope.canChooseCustomer })
  const warehouses = useWarehouseOptions({ enabled: access.canRead })
  const products = useProductFilterOptions(filters.cliente || undefined)
  const locations = useLocationOptions({
    warehouseId: filters.deposito || undefined,
    storableOnly: true,
    enabled: access.canRead && view === "saldos",
  })
  const showCustomer = !scope.isExternal
  // La vista no cuenta como filtro para "Limpiar filtros".
  const hasFilters = list.q !== "" || FILTER_KEYS.some((key) => key !== "vista" && filters[key])

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Inventario"
        description="Existencia física, disponible, reservada, bloqueada, en inspección y en tránsito."
      />
      <Tabs
        value={view}
        onValueChange={(next) => update({ filters: { vista: next === "saldos" ? "saldos" : "" } })}
      >
        <TabsList aria-label="Vista del inventario">
          <TabsTrigger value="resumen">Resumen</TabsTrigger>
          <TabsTrigger value="saldos">Saldos detallados</TabsTrigger>
        </TabsList>
      </Tabs>

      <Card className="gap-0 py-0">
        <CardHeader className="flex flex-col gap-3 border-b px-4 py-4 [.border-b]:pb-4">
          <div className="flex w-full flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
            <SearchInput
              label="Buscar en el inventario"
              placeholder="SKU o nombre del producto…"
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
                onChange={(deposito) => update({ filters: { deposito, ubicacion: "" } })}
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
            {view === "saldos" && (
              <>
                {access.canRead && (
                  <FilterSelect
                    label="Filtrar por ubicación"
                    allLabel={filters.deposito ? "Todas las ubicaciones" : "Elegí un depósito"}
                    value={filters.ubicacion}
                    options={locations.options}
                    disabled={!filters.deposito}
                    onChange={(ubicacion) => update({ filters: { ubicacion } })}
                  />
                )}
                <FilterSelect
                  label="Filtrar por estado"
                  allLabel="Todos los estados"
                  value={filters.situacion}
                  options={STATUS_OPTIONS}
                  onChange={(situacion) => update({ filters: { situacion } })}
                />
                <FilterSelect
                  label="Saldos en cero"
                  allLabel="Solo con existencia"
                  value={filters.ceros}
                  options={ZERO_OPTIONS}
                  onChange={(ceros) => update({ filters: { ceros } })}
                />
              </>
            )}
            {hasFilters && (
              <Button
                variant="ghost"
                size="sm"
                onClick={() =>
                  update({
                    q: "",
                    filters: Object.fromEntries(
                      FILTER_KEYS.filter((key) => key !== "vista").map((key) => [key, ""])
                    ),
                  })
                }
              >
                Limpiar filtros
              </Button>
            )}
          </div>
          {!access.canRead && !scope.isExternal && (
            <p className="text-xs text-muted-foreground">
              Los filtros por depósito y ubicación requieren el permiso para consultar depósitos.
            </p>
          )}
        </CardHeader>
        {view === "resumen" ? (
          <SummaryView
            list={list}
            showCustomer={showCustomer}
            canFilterWarehouse={access.canRead}
          />
        ) : (
          <BalancesView list={list} showCustomer={showCustomer} />
        )}
      </Card>
      <p className="text-xs text-muted-foreground">
        Física = disponible + bloqueada + en inspección. La mercadería en tránsito no suma a la
        física de ningún depósito. Ver también los{" "}
        <Link to="/movimientos" className="underline">
          movimientos
        </Link>
        .
      </p>
    </div>
  )
}
