import { Layers, Plus } from "lucide-react"
import { useState } from "react"

import { ConfirmDialog, type ConfirmRequest } from "@/components/confirm-dialog"
import {
  ReasonDialog,
  type ReasonRequest,
  type StatusChangeRequest,
} from "@/components/reason-dialog"
import { EmptyState, QueryError } from "@/components/data-states"
import { FilterSelect } from "@/components/filter-select"
import { PageHeader } from "@/components/page-header"
import { PaginationBar } from "@/components/pagination-bar"
import { SearchInput } from "@/components/search-input"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardFooter, CardHeader } from "@/components/ui/card"
import { useAuth } from "@/features/auth/auth-context"
import { Can } from "@/features/auth/can"
import { useCustomerOptions, useCustomerScope } from "@/features/customers/use-customers"
import { LotFormDialog } from "@/features/lots/lot-form-dialog"
import { lotStatusRequest } from "@/features/lots/lot-status"
import { LotsTable } from "@/features/lots/lots-table"
import { useCanReleaseLots, useLots, useSaveLot } from "@/features/lots/use-lots"
import { useProducts } from "@/features/products/use-products"
import { useListSearchParams } from "@/hooks/use-list-params"
import { usePageClamp } from "@/hooks/use-page-clamp"
import { LOT_STATUS_LABELS, optionsFrom } from "@/lib/catalog-labels"
import { pluralize } from "@/lib/format"
import { LOT_STATUSES, type Lot, type LotStatus } from "@/types/lots"

export const LOTS_PAGE_SIZE = 20
const STATUS_OPTIONS = optionsFrom(LOT_STATUS_LABELS, LOT_STATUSES)
const EXPIRY_OPTIONS = [
  { value: "vencidos", label: "Vencidos" },
  { value: "vigentes", label: "No vencidos" },
]

export function LotsPage() {
  const { hasPermission } = useAuth()
  const scope = useCustomerScope()
  const list = useListSearchParams(["cliente", "producto", "situacion", "vencimiento"] as const)
  const { update, filters } = list
  const customers = useCustomerOptions({ enabled: scope.canChooseCustomer })
  const products = useProducts({
    page: 1,
    page_size: 100,
    tracking_type: "LOT",
    customer_id: filters.cliente || undefined,
  })
  const productOptions = (products.data?.items ?? []).map((p) => ({
    value: p.id,
    label: `${p.sku} — ${p.name}`,
  }))
  const status = LOT_STATUSES.includes(filters.situacion as LotStatus)
    ? (filters.situacion as LotStatus)
    : undefined

  const { data, error, isPending, isError, isFetching, isPlaceholderData, refetch } = useLots({
    page: list.page,
    page_size: LOTS_PAGE_SIZE,
    q: list.q || undefined,
    customer_id: filters.cliente || undefined,
    product_id: filters.producto || undefined,
    status,
    expired:
      filters.vencimiento === "vencidos"
        ? true
        : filters.vencimiento === "vigentes"
          ? false
          : undefined,
  })
  const save = useSaveLot()
  const [creating, setCreating] = useState(false)
  const [editing, setEditing] = useState<Lot | null>(null)
  const [confirm, setConfirm] = useState<ConfirmRequest | null>(null)
  const [reason, setReason] = useState<ReasonRequest | null>(null)
  const canRelease = useCanReleaseLots()
  const openStatusChange = (change: StatusChangeRequest) => {
    if (change.kind === "reason") setReason(change.request)
    else setConfirm(change.request)
  }

  usePageClamp(data, isPlaceholderData, list.page, (page) => update({ page }))

  const items = data?.items ?? []

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Lotes"
        description="Lotes de los productos con seguimiento por lote, con su vencimiento y estado."
        actions={
          <Can permission="lots.manage">
            <Button onClick={() => setCreating(true)}>
              <Plus aria-hidden="true" />
              Nuevo lote
            </Button>
          </Can>
        }
      />

      <Card className="gap-0 py-0">
        <CardHeader className="flex flex-col gap-3 border-b px-4 py-4 [.border-b]:pb-4">
          <div className="flex w-full flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
            <SearchInput
              label="Buscar lotes"
              placeholder="Buscar por código de lote…"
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
            <FilterSelect
              label="Filtrar por producto"
              allLabel="Todos los productos"
              value={filters.producto}
              options={productOptions}
              onChange={(producto) => update({ filters: { producto } })}
              className="sm:w-56"
            />
            <FilterSelect
              label="Filtrar por estado"
              allLabel="Todos los estados"
              value={filters.situacion}
              options={STATUS_OPTIONS}
              onChange={(situacion) => update({ filters: { situacion } })}
            />
            <FilterSelect
              label="Filtrar por vencimiento"
              allLabel="Cualquier vencimiento"
              value={filters.vencimiento}
              options={EXPIRY_OPTIONS}
              onChange={(vencimiento) => update({ filters: { vencimiento } })}
            />
          </div>
          {data && (
            <p className="text-sm text-muted-foreground">
              {pluralize(data.total, "lote", "lotes")}
            </p>
          )}
        </CardHeader>

        <CardContent className="px-0">
          {isPending && (
            <span role="status" className="sr-only">
              Cargando lotes…
            </span>
          )}
          {isError ? (
            <div className="p-4">
              <QueryError
                title="No se pudieron cargar los lotes."
                error={error}
                onRetry={() => void refetch()}
                retrying={isFetching}
              />
            </div>
          ) : !isPending && items.length === 0 ? (
            <EmptyState
              icon={list.hasFilters ? undefined : Layers}
              title={
                list.hasFilters
                  ? "No hay lotes que coincidan con los filtros."
                  : "Todavía no hay lotes."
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
            <LotsTable
              lots={items}
              loading={isPending}
              stale={isPlaceholderData}
              canManage={hasPermission("lots.manage")}
              canRelease={canRelease}
              onEdit={setEditing}
              onStatus={(lot, next) =>
                openStatusChange(lotStatusRequest(lot, next, save.mutateAsync))
              }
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

      <LotFormDialog open={creating} onOpenChange={setCreating} />
      <LotFormDialog
        open={editing !== null}
        onOpenChange={(open) => !open && setEditing(null)}
        lot={editing ?? undefined}
      />
      <ConfirmDialog request={confirm} onClose={() => setConfirm(null)} />
      <ReasonDialog request={reason} onClose={() => setReason(null)} />
    </div>
  )
}
