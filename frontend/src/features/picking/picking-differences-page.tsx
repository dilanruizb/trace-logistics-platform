import { ClipboardCheck, FileWarning } from "lucide-react"
import { useState } from "react"
import { Link } from "react-router"

import { EmptyState, QueryError, TableSkeletonRows } from "@/components/data-states"
import { FilterSelect } from "@/components/filter-select"
import { PageHeader } from "@/components/page-header"
import { PaginationBar } from "@/components/pagination-bar"
import { ReasonDialog, type ReasonRequest } from "@/components/reason-dialog"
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
import { usePickingDifferences, useReviewDifference } from "@/features/picking/use-picking"
import { useWarehouseAccess, useWarehouseOptions } from "@/features/warehouses/use-warehouses"
import { useListSearchParams } from "@/hooks/use-list-params"
import { usePageClamp } from "@/hooks/use-page-clamp"
import { formatDateTime, pluralize } from "@/lib/format"
import { DIFFERENCE_REASON_LABELS } from "@/lib/order-labels"
import { formatQuantity } from "@/lib/quantity"
import { cn } from "@/lib/utils"
import type { PickingDifference } from "@/types/picking"

export const DIFFERENCES_PAGE_SIZE = 20
const REVIEW_OPTIONS = [
  { value: "pendientes", label: "Sin revisar" },
  { value: "revisadas", label: "Revisadas" },
]

function productText(difference: PickingDifference): string {
  return `${difference.product_sku} — ${difference.product_name}`
}

export function PickingDifferencesPage() {
  const { hasPermission } = useAuth()
  const scope = useCustomerScope()
  const access = useWarehouseAccess()
  const list = useListSearchParams(["revision", "cliente", "deposito"] as const)
  const { update, filters } = list
  const customers = useCustomerOptions({ enabled: scope.canChooseCustomer })
  const warehouses = useWarehouseOptions({ enabled: access.canRead })
  const review = useReviewDifference()
  const [reason, setReason] = useState<ReasonRequest | null>(null)

  const reviewed =
    filters.revision === "revisadas" ? true : filters.revision === "pendientes" ? false : undefined
  const { data, error, isPending, isError, isFetching, isPlaceholderData, refetch } =
    usePickingDifferences({
      page: list.page,
      page_size: DIFFERENCES_PAGE_SIZE,
      reviewed,
      customer_id: filters.cliente || undefined,
      warehouse_id: filters.deposito || undefined,
    })
  usePageClamp(data, isPlaceholderData, list.page, (page) => update({ page }))
  const items = data?.items ?? []
  const canReview = hasPermission("orders.manage")

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Diferencias de picking"
        description="Mercadería que no se pudo recoger: quedó bloqueada en su ubicación hasta revisarla."
      />
      <Card className="gap-0 py-0">
        <CardHeader className="flex flex-col gap-3 border-b px-4 py-4 [.border-b]:pb-4">
          <div className="flex w-full flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
            <FilterSelect
              label="Filtrar por revisión"
              allLabel="Todas"
              value={filters.revision}
              options={REVIEW_OPTIONS}
              onChange={(revision) => update({ filters: { revision } })}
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
              {pluralize(data.total, "diferencia", "diferencias")}
            </p>
          )}
        </CardHeader>
        <CardContent className="px-0">
          {isPending && (
            <span role="status" className="sr-only">
              Cargando diferencias de picking…
            </span>
          )}
          {isError ? (
            <div className="p-4">
              <QueryError
                title="No se pudieron cargar las diferencias de picking."
                error={error}
                onRetry={() => void refetch()}
                retrying={isFetching}
              />
            </div>
          ) : !isPending && items.length === 0 ? (
            <EmptyState
              icon={list.hasFilters ? undefined : FileWarning}
              title={
                list.hasFilters
                  ? "No hay diferencias que coincidan con los filtros."
                  : "No hay diferencias de picking registradas."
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
              aria-label="Diferencias de picking"
              aria-busy={isPending || isPlaceholderData}
              className={cn(isPlaceholderData && "opacity-60 transition-opacity")}
            >
              <TableHeader className="bg-muted/40">
                <TableRow className="hover:bg-transparent">
                  <TableHead className="px-4">Producto</TableHead>
                  <TableHead className="hidden px-4 md:table-cell">Preparación</TableHead>
                  <TableHead className="px-4 text-right">Faltante</TableHead>
                  <TableHead className="hidden px-4 sm:table-cell">Motivo</TableHead>
                  <TableHead className="px-4">Revisión</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {isPending ? (
                  <TableSkeletonRows columns={5} />
                ) : (
                  items.map((difference) => {
                    const lot = difference.lot_code
                    const serial = difference.serial_number
                    return (
                      <TableRow key={difference.id}>
                        <TableCell className="px-4 py-3">
                          <div className="flex min-w-0 flex-col gap-0.5">
                            <span className="max-w-72 truncate">{productText(difference)}</span>
                            <span className="font-mono text-xs text-muted-foreground">
                              {[
                                difference.location_code,
                                lot && `Lote ${lot}`,
                                serial && `Serie ${serial}`,
                              ]
                                .filter(Boolean)
                                .join(" · ")}
                            </span>
                          </div>
                        </TableCell>
                        <TableCell className="hidden px-4 py-3 md:table-cell">
                          <div className="flex flex-col gap-0.5 text-sm">
                            <Link
                              to={`/preparacion/${difference.picking_order_id}`}
                              className="font-mono hover:underline"
                            >
                              {difference.picking_number}
                            </Link>
                            <Link
                              to={`/pedidos/${difference.order_id}`}
                              className="font-mono text-xs text-muted-foreground hover:underline"
                            >
                              {difference.order_number}
                            </Link>
                          </div>
                        </TableCell>
                        <TableCell className="px-4 py-3 text-right tabular-nums">
                          <span className="font-medium">
                            {formatQuantity(difference.missing_quantity)}
                          </span>
                          <div className="text-xs text-muted-foreground">
                            de {formatQuantity(difference.expected_quantity)}
                          </div>
                        </TableCell>
                        <TableCell className="hidden px-4 py-3 text-sm sm:table-cell">
                          {DIFFERENCE_REASON_LABELS[difference.reason] ?? difference.reason}
                          {difference.notes && (
                            <div className="text-xs text-muted-foreground">{difference.notes}</div>
                          )}
                          <div className="text-xs text-muted-foreground">
                            {difference.reported_by?.full_name ?? "—"} ·{" "}
                            {formatDateTime(difference.reported_at)}
                          </div>
                        </TableCell>
                        <TableCell className="px-4 py-3">
                          {difference.reviewed ? (
                            <div className="flex flex-col items-start gap-1">
                              <ToneBadge tone="success">Revisada</ToneBadge>
                              <span className="text-xs text-muted-foreground">
                                {difference.reviewed_by?.full_name ?? "—"}
                                {difference.review_notes && `: ${difference.review_notes}`}
                              </span>
                            </div>
                          ) : canReview ? (
                            <Button
                              size="sm"
                              variant="outline"
                              aria-label={`Revisar diferencia de ${productText(difference)}`}
                              onClick={() =>
                                setReason({
                                  title: "Revisar diferencia de picking",
                                  description:
                                    "La existencia bloqueada se corrige con las operaciones de inventario (liberar, ajustar o dar de baja).",
                                  label: "Notas de la revisión",
                                  confirmLabel: "Marcar como revisada",
                                  fieldName: "notes",
                                  onConfirm: (text) =>
                                    review.mutateAsync({ id: difference.id, notes: text ?? "" }),
                                })
                              }
                            >
                              <ClipboardCheck aria-hidden="true" />
                              Revisar
                            </Button>
                          ) : (
                            <ToneBadge tone="warning">Sin revisar</ToneBadge>
                          )}
                        </TableCell>
                      </TableRow>
                    )
                  })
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
      <ReasonDialog request={reason} onClose={() => setReason(null)} />
    </div>
  )
}
