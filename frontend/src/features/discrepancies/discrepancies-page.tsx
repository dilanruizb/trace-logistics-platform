import { ClipboardCheck } from "lucide-react"
import { useState } from "react"

import { EmptyState, QueryError } from "@/components/data-states"
import { FilterSelect } from "@/components/filter-select"
import { PageHeader } from "@/components/page-header"
import { PaginationBar } from "@/components/pagination-bar"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardFooter, CardHeader } from "@/components/ui/card"
import { useAuth } from "@/features/auth/auth-context"
import { useCustomerOptions, useCustomerScope } from "@/features/customers/use-customers"
import { DiscrepanciesTable } from "@/features/discrepancies/discrepancies-table"
import { ResolveDiscrepancyDialog } from "@/features/discrepancies/resolve-discrepancy-dialog"
import { useDiscrepancies } from "@/features/discrepancies/use-discrepancies"
import { useWarehouseAccess, useWarehouseOptions } from "@/features/warehouses/use-warehouses"
import { useListSearchParams } from "@/hooks/use-list-params"
import { usePageClamp } from "@/hooks/use-page-clamp"
import { optionsFrom } from "@/lib/catalog-labels"
import { pluralize } from "@/lib/format"
import { DISCREPANCY_STATUS_LABELS, DISCREPANCY_TYPE_LABELS } from "@/lib/inventory-labels"
import {
  DISCREPANCY_STATUSES,
  DISCREPANCY_TYPES,
  type Discrepancy,
  type DiscrepancyStatus,
  type DiscrepancyType,
} from "@/types/discrepancies"

export const DISCREPANCIES_PAGE_SIZE = 20
const STATUS_OPTIONS = optionsFrom(DISCREPANCY_STATUS_LABELS, DISCREPANCY_STATUSES)
const TYPE_OPTIONS = optionsFrom(DISCREPANCY_TYPE_LABELS, DISCREPANCY_TYPES)

export function DiscrepanciesPage() {
  const { hasPermission } = useAuth()
  const scope = useCustomerScope()
  const access = useWarehouseAccess()
  const list = useListSearchParams(["situacion", "tipo", "deposito", "cliente"] as const)
  const { update, filters } = list
  const customers = useCustomerOptions({ enabled: scope.canChooseCustomer })
  const warehouses = useWarehouseOptions({ enabled: access.canRead })
  const status = DISCREPANCY_STATUSES.includes(filters.situacion as DiscrepancyStatus)
    ? (filters.situacion as DiscrepancyStatus)
    : undefined
  const type = DISCREPANCY_TYPES.includes(filters.tipo as DiscrepancyType)
    ? (filters.tipo as DiscrepancyType)
    : undefined

  const { data, error, isPending, isError, isFetching, isPlaceholderData, refetch } =
    useDiscrepancies({
      page: list.page,
      page_size: DISCREPANCIES_PAGE_SIZE,
      status,
      discrepancy_type: type,
      warehouse_id: filters.deposito || undefined,
      customer_id: filters.cliente || undefined,
    })
  const [resolving, setResolving] = useState<Discrepancy | null>(null)
  usePageClamp(data, isPlaceholderData, list.page, (page) => update({ page }))

  const canResolve = !scope.isExternal && hasPermission("discrepancies.resolve")
  const items = data?.items ?? []

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Discrepancias"
        description="Faltantes, sobrantes, daños y productos no esperados detectados en las recepciones."
      />
      <Card className="gap-0 py-0">
        <CardHeader className="flex flex-col gap-3 border-b px-4 py-4 [.border-b]:pb-4">
          <div className="flex w-full flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
            <FilterSelect
              label="Filtrar por estado"
              allLabel="Todos los estados"
              value={filters.situacion}
              options={STATUS_OPTIONS}
              onChange={(situacion) => update({ filters: { situacion } })}
            />
            <FilterSelect
              label="Filtrar por tipo"
              allLabel="Todos los tipos"
              value={filters.tipo}
              options={TYPE_OPTIONS}
              onChange={(tipo) => update({ filters: { tipo } })}
            />
            {access.canRead && (
              <FilterSelect
                label="Filtrar por depósito"
                allLabel="Todos los depósitos"
                value={filters.deposito}
                options={warehouses.options}
                onChange={(deposito) => update({ filters: { deposito } })}
              />
            )}
            {scope.canChooseCustomer && (
              <FilterSelect
                label="Filtrar por cliente"
                allLabel="Todos los clientes"
                value={filters.cliente}
                options={customers.options}
                onChange={(cliente) => update({ filters: { cliente } })}
              />
            )}
          </div>
          {data && (
            <p className="text-sm text-muted-foreground">
              {pluralize(data.total, "discrepancia", "discrepancias")}
            </p>
          )}
        </CardHeader>
        <CardContent className="px-0">
          {isPending && (
            <span role="status" className="sr-only">
              Cargando discrepancias…
            </span>
          )}
          {isError ? (
            <div className="p-4">
              <QueryError
                title="No se pudieron cargar las discrepancias."
                error={error}
                onRetry={() => void refetch()}
                retrying={isFetching}
              />
            </div>
          ) : !isPending && items.length === 0 ? (
            <EmptyState
              icon={list.hasFilters ? undefined : ClipboardCheck}
              title={
                list.hasFilters
                  ? "No hay discrepancias que coincidan con los filtros."
                  : "No hay discrepancias registradas."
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
            <DiscrepanciesTable
              items={items}
              isPending={isPending}
              isPlaceholderData={isPlaceholderData}
              showOrder
              showCustomer={!scope.isExternal}
              onResolve={canResolve ? setResolving : undefined}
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
      <ResolveDiscrepancyDialog discrepancy={resolving} onClose={() => setResolving(null)} />
    </div>
  )
}
