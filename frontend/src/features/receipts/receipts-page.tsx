import { PackageCheck } from "lucide-react"

import { EmptyState, QueryError } from "@/components/data-states"
import { FilterSelect } from "@/components/filter-select"
import { PageHeader } from "@/components/page-header"
import { PaginationBar } from "@/components/pagination-bar"
import { SearchInput } from "@/components/search-input"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardFooter, CardHeader } from "@/components/ui/card"
import { useCustomerOptions, useCustomerScope } from "@/features/customers/use-customers"
import { ReceiptsTable } from "@/features/receipts/receipts-table"
import { useReceipts } from "@/features/receipts/use-receipts"
import { useWarehouseAccess, useWarehouseOptions } from "@/features/warehouses/use-warehouses"
import { useListSearchParams } from "@/hooks/use-list-params"
import { usePageClamp } from "@/hooks/use-page-clamp"
import { pluralize } from "@/lib/format"

export const RECEIPTS_PAGE_SIZE = 20

export function ReceiptsPage() {
  const scope = useCustomerScope()
  const access = useWarehouseAccess()
  const list = useListSearchParams(["cliente", "deposito"] as const)
  const { update, filters } = list
  const customers = useCustomerOptions({ enabled: scope.canChooseCustomer })
  const warehouses = useWarehouseOptions({ enabled: access.canRead })
  const { data, error, isPending, isError, isFetching, isPlaceholderData, refetch } = useReceipts({
    page: list.page,
    page_size: RECEIPTS_PAGE_SIZE,
    q: list.q || undefined,
    customer_id: filters.cliente || undefined,
    warehouse_id: filters.deposito || undefined,
  })
  usePageClamp(data, isPlaceholderData, list.page, (page) => update({ page }))
  const items = data?.items ?? []

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Recepciones"
        description="Mercadería recibida y confirmada, con sus evidencias y discrepancias."
      />
      <Card className="gap-0 py-0">
        <CardHeader className="flex flex-col gap-3 border-b px-4 py-4 [.border-b]:pb-4">
          <div className="flex w-full flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
            <SearchInput
              label="Buscar recepciones"
              placeholder="Número de recepción u orden…"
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
          </div>
          {data && (
            <p className="text-sm text-muted-foreground">
              {pluralize(data.total, "recepción", "recepciones")}
            </p>
          )}
        </CardHeader>
        <CardContent className="px-0">
          {isPending && (
            <span role="status" className="sr-only">
              Cargando recepciones…
            </span>
          )}
          {isError ? (
            <div className="p-4">
              <QueryError
                title="No se pudieron cargar las recepciones."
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
                  ? "No hay recepciones que coincidan con los filtros."
                  : "Todavía no hay recepciones registradas."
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
            <ReceiptsTable
              items={items}
              isPending={isPending}
              isPlaceholderData={isPlaceholderData}
              showOrder
              showCustomer={!scope.isExternal}
            />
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
