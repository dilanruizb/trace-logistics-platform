import { Plus, Truck } from "lucide-react"
import { useState } from "react"
import { Link } from "react-router"

import { ActiveBadge } from "@/components/active-badge"
import { EmptyState, QueryError, TableSkeletonRows } from "@/components/data-states"
import { PageHeader } from "@/components/page-header"
import { PaginationBar } from "@/components/pagination-bar"
import { SearchInput } from "@/components/search-input"
import { StatusFilter } from "@/components/status-filter"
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
import { CarrierFormDialog } from "@/features/carriers/carrier-form-dialog"
import { useCarrierAccess, useCarriers } from "@/features/carriers/use-carriers"
import { TextFilter } from "@/features/carriers/text-filter"
import { useListSearchParams } from "@/hooks/use-list-params"
import { usePageClamp } from "@/hooks/use-page-clamp"
import { INTEGRATION_LABELS } from "@/lib/shipment-labels"
import { pluralize } from "@/lib/format"
import { cn } from "@/lib/utils"

export const CARRIERS_PAGE_SIZE = 20

export function CarriersPage() {
  const access = useCarrierAccess()
  const list = useListSearchParams(["provincia"] as const)
  const { update, filters } = list
  const [creating, setCreating] = useState(false)
  const { data, error, isPending, isError, isFetching, isPlaceholderData, refetch } = useCarriers({
    page: list.page,
    page_size: CARRIERS_PAGE_SIZE,
    q: list.q || undefined,
    is_active: list.isActive,
    province: filters.provincia || undefined,
  })
  usePageClamp(data, isPlaceholderData, list.page, (page) => update({ page }))
  const items = data?.items ?? []

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Transportistas"
        description="Empresas de transporte, sus servicios, contactos y zonas de cobertura."
        actions={
          access.canManage ? (
            <Button onClick={() => setCreating(true)}>
              <Plus aria-hidden="true" />
              Nuevo transportista
            </Button>
          ) : undefined
        }
      />
      <Card className="gap-0 py-0">
        <CardHeader className="flex flex-col gap-3 border-b px-4 py-4 [.border-b]:pb-4">
          <div className="flex w-full flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
            <SearchInput
              label="Buscar transportistas"
              placeholder="Código, razón social o CUIT…"
              value={list.q}
              onSearch={(q) => update({ q })}
            />
            <StatusFilter value={list.status} onChange={(status) => update({ status })} />
            <TextFilter
              label="Filtrar por provincia"
              placeholder="Provincia"
              value={filters.provincia}
              onChange={(provincia) => update({ filters: { provincia } })}
            />
          </div>
          {data && (
            <p className="text-sm text-muted-foreground">
              {pluralize(data.total, "transportista", "transportistas")}
            </p>
          )}
        </CardHeader>
        <CardContent className="px-0">
          {isPending && (
            <span role="status" className="sr-only">
              Cargando transportistas…
            </span>
          )}
          {isError ? (
            <div className="p-4">
              <QueryError
                title="No se pudieron cargar los transportistas."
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
                  ? "No hay transportistas que coincidan con los filtros."
                  : "Todavía no hay transportistas."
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
              aria-label="Transportistas"
              aria-busy={isPending || isPlaceholderData}
              className={cn(isPlaceholderData && "opacity-60 transition-opacity")}
            >
              <TableHeader className="bg-muted/40">
                <TableRow className="hover:bg-transparent">
                  <TableHead className="px-4">Transportista</TableHead>
                  <TableHead className="hidden px-4 md:table-cell">CUIT</TableHead>
                  <TableHead className="hidden px-4 md:table-cell">Integración</TableHead>
                  <TableHead className="hidden px-4 text-right lg:table-cell">Servicios</TableHead>
                  <TableHead className="px-4">Estado</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {isPending ? (
                  <TableSkeletonRows columns={5} />
                ) : (
                  items.map((carrier) => (
                    <TableRow key={carrier.id}>
                      <TableCell className="px-4 py-3">
                        <div className="flex min-w-0 flex-col gap-0.5">
                          <Link
                            to={`/transportistas/${carrier.id}`}
                            className="max-w-64 truncate font-medium hover:underline"
                          >
                            {carrier.name}
                          </Link>
                          <span className="font-mono text-xs text-muted-foreground">
                            {carrier.code}
                          </span>
                        </div>
                      </TableCell>
                      <TableCell className="hidden px-4 py-3 md:table-cell">
                        {carrier.tax_id ?? "—"}
                      </TableCell>
                      <TableCell className="hidden px-4 py-3 md:table-cell">
                        {INTEGRATION_LABELS[carrier.integration_type]}
                      </TableCell>
                      <TableCell className="hidden px-4 py-3 text-right tabular-nums lg:table-cell">
                        {carrier.services.length}
                      </TableCell>
                      <TableCell className="px-4 py-3">
                        <ActiveBadge active={carrier.is_active} />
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
      <CarrierFormDialog open={creating} onOpenChange={setCreating} />
    </div>
  )
}
