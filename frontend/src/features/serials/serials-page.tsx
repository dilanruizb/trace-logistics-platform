import { Hash, Plus } from "lucide-react"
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
import { useCanReleaseLots } from "@/features/lots/use-lots"
import { useProducts } from "@/features/products/use-products"
import { SerialFormDialog } from "@/features/serials/serial-form-dialog"
import { serialStatusRequest } from "@/features/serials/serial-status"
import { SerialsTable } from "@/features/serials/serials-table"
import { useSaveSerial, useSerials } from "@/features/serials/use-serials"
import { useListSearchParams } from "@/hooks/use-list-params"
import { usePageClamp } from "@/hooks/use-page-clamp"
import { optionsFrom, SERIAL_STATUS_LABELS } from "@/lib/catalog-labels"
import { pluralize } from "@/lib/format"
import { SERIAL_STATUSES, type Serial, type SerialStatus } from "@/types/serials"

export const SERIALS_PAGE_SIZE = 20
const STATUS_OPTIONS = optionsFrom(SERIAL_STATUS_LABELS, SERIAL_STATUSES)

export function SerialsPage() {
  const { hasPermission } = useAuth()
  const scope = useCustomerScope()
  const list = useListSearchParams(["cliente", "producto", "situacion"] as const)
  const { update, filters } = list
  const customers = useCustomerOptions({ enabled: scope.canChooseCustomer })
  const products = useProducts({
    page: 1,
    page_size: 100,
    tracking_type: "SERIAL",
    customer_id: filters.cliente || undefined,
  })
  const productOptions = (products.data?.items ?? []).map((p) => ({
    value: p.id,
    label: `${p.sku} — ${p.name}`,
  }))
  const status = SERIAL_STATUSES.includes(filters.situacion as SerialStatus)
    ? (filters.situacion as SerialStatus)
    : undefined

  const { data, error, isPending, isError, isFetching, isPlaceholderData, refetch } = useSerials({
    page: list.page,
    page_size: SERIALS_PAGE_SIZE,
    q: list.q || undefined,
    customer_id: filters.cliente || undefined,
    product_id: filters.producto || undefined,
    status,
  })
  const save = useSaveSerial()
  const [creating, setCreating] = useState(false)
  const [editing, setEditing] = useState<Serial | null>(null)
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
        title="Números de serie"
        description="Unidades identificadas individualmente de los productos con seguimiento por serie."
        actions={
          <Can permission="lots.manage">
            <Button onClick={() => setCreating(true)}>
              <Plus aria-hidden="true" />
              Nuevo número de serie
            </Button>
          </Can>
        }
      />

      <Card className="gap-0 py-0">
        <CardHeader className="flex flex-col gap-3 border-b px-4 py-4 [.border-b]:pb-4">
          <div className="flex w-full flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
            <SearchInput
              label="Buscar números de serie"
              placeholder="Buscar por número de serie…"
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
          </div>
          {data && (
            <p className="text-sm text-muted-foreground">
              {pluralize(data.total, "número de serie", "números de serie")}
            </p>
          )}
        </CardHeader>

        <CardContent className="px-0">
          {isPending && (
            <span role="status" className="sr-only">
              Cargando números de serie…
            </span>
          )}
          {isError ? (
            <div className="p-4">
              <QueryError
                title="No se pudieron cargar los números de serie."
                error={error}
                onRetry={() => void refetch()}
                retrying={isFetching}
              />
            </div>
          ) : !isPending && items.length === 0 ? (
            <EmptyState
              icon={list.hasFilters ? undefined : Hash}
              title={
                list.hasFilters
                  ? "No hay números de serie que coincidan con los filtros."
                  : "Todavía no hay números de serie."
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
            <SerialsTable
              serials={items}
              loading={isPending}
              stale={isPlaceholderData}
              canManage={hasPermission("lots.manage")}
              canRelease={canRelease}
              onEdit={setEditing}
              onStatus={(serial, next) =>
                openStatusChange(serialStatusRequest(serial, next, save.mutateAsync))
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

      <SerialFormDialog open={creating} onOpenChange={setCreating} />
      <SerialFormDialog
        open={editing !== null}
        onOpenChange={(open) => !open && setEditing(null)}
        serial={editing ?? undefined}
      />
      <ConfirmDialog request={confirm} onClose={() => setConfirm(null)} />
      <ReasonDialog request={reason} onClose={() => setReason(null)} />
    </div>
  )
}
