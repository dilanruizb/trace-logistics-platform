import {
  Eye,
  MoreHorizontal,
  Pencil,
  Plus,
  Power,
  PowerOff,
  Warehouse as WarehouseIcon,
} from "lucide-react"
import { useState } from "react"
import { Link, useNavigate } from "react-router"

import { ActiveBadge } from "@/components/active-badge"
import { ConfirmDialog, type ConfirmRequest } from "@/components/confirm-dialog"
import { EmptyState, QueryError, TableSkeletonRows } from "@/components/data-states"
import { PageHeader } from "@/components/page-header"
import { PaginationBar } from "@/components/pagination-bar"
import { SearchInput } from "@/components/search-input"
import { StatusFilter } from "@/components/status-filter"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardFooter, CardHeader } from "@/components/ui/card"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { WarehouseFormDialog } from "@/features/warehouses/warehouse-form-dialog"
import { warehouseStatusRequest } from "@/features/warehouses/warehouse-status"
import {
  useSetWarehouseActive,
  useWarehouseAccess,
  useWarehouses,
} from "@/features/warehouses/use-warehouses"
import { useListSearchParams } from "@/hooks/use-list-params"
import { usePageClamp } from "@/hooks/use-page-clamp"
import { pluralize } from "@/lib/format"
import { cn } from "@/lib/utils"
import type { Warehouse } from "@/types/warehouses"

export const WAREHOUSES_PAGE_SIZE = 20
const COLUMN_COUNT = 5

export function WarehousesPage() {
  const navigate = useNavigate()
  const access = useWarehouseAccess()
  const list = useListSearchParams()
  const { update } = list
  const { data, error, isPending, isError, isFetching, isPlaceholderData, refetch } = useWarehouses(
    {
      page: list.page,
      page_size: WAREHOUSES_PAGE_SIZE,
      q: list.q || undefined,
      is_active: list.isActive,
    }
  )
  const setActive = useSetWarehouseActive()
  const [creating, setCreating] = useState(false)
  const [editing, setEditing] = useState<Warehouse | null>(null)
  const [confirm, setConfirm] = useState<ConfirmRequest | null>(null)

  usePageClamp(data, isPlaceholderData, list.page, (page) => update({ page }))
  const items = data?.items ?? []

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Depósitos"
        description="Depósitos del operador logístico y su estructura de ubicaciones."
        actions={
          access.canManage && (
            <Button onClick={() => setCreating(true)}>
              <Plus aria-hidden="true" />
              Nuevo depósito
            </Button>
          )
        }
      />

      <Card className="gap-0 py-0">
        <CardHeader className="flex flex-col gap-3 border-b px-4 py-4 [.border-b]:pb-4">
          <div className="flex w-full flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
            <SearchInput
              label="Buscar depósitos"
              placeholder="Código, nombre o ciudad…"
              value={list.q}
              onSearch={(q) => update({ q })}
            />
            <StatusFilter value={list.status} onChange={(status) => update({ status })} />
          </div>
          {data && (
            <p className="text-sm text-muted-foreground">
              {pluralize(data.total, "depósito", "depósitos")}
            </p>
          )}
        </CardHeader>
        <CardContent className="px-0">
          {isPending && (
            <span role="status" className="sr-only">
              Cargando depósitos…
            </span>
          )}
          {isError ? (
            <div className="p-4">
              <QueryError
                title="No se pudieron cargar los depósitos."
                error={error}
                onRetry={() => void refetch()}
                retrying={isFetching}
              />
            </div>
          ) : !isPending && items.length === 0 ? (
            <EmptyState
              icon={list.hasFilters ? undefined : WarehouseIcon}
              title={
                list.hasFilters
                  ? "No hay depósitos que coincidan con los filtros."
                  : "Todavía no hay depósitos registrados."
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
              aria-label="Depósitos"
              aria-busy={isPending || isPlaceholderData}
              className={cn(isPlaceholderData && "opacity-60 transition-opacity")}
            >
              <TableHeader className="bg-muted/40">
                <TableRow className="hover:bg-transparent">
                  <TableHead className="px-4">Depósito</TableHead>
                  <TableHead className="hidden px-4 md:table-cell">Localidad</TableHead>
                  <TableHead className="hidden px-4 sm:table-cell">Ubicaciones</TableHead>
                  <TableHead className="px-4">Estado</TableHead>
                  <TableHead className="px-4">
                    <span className="sr-only">Acciones</span>
                  </TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {isPending ? (
                  <TableSkeletonRows columns={COLUMN_COUNT} />
                ) : (
                  items.map((warehouse) => (
                    <TableRow key={warehouse.id}>
                      <TableCell className="px-4 py-3">
                        <div className="flex min-w-0 flex-col gap-0.5">
                          <Link
                            to={`/depositos/${warehouse.id}`}
                            className="max-w-80 truncate font-medium hover:underline"
                          >
                            {warehouse.name}
                          </Link>
                          <span className="font-mono text-xs text-muted-foreground">
                            {warehouse.code}
                          </span>
                        </div>
                      </TableCell>
                      <TableCell className="hidden px-4 py-3 text-muted-foreground md:table-cell">
                        {[warehouse.city, warehouse.province, warehouse.country_code]
                          .filter(Boolean)
                          .join(", ")}
                      </TableCell>
                      <TableCell className="hidden px-4 py-3 tabular-nums sm:table-cell">
                        {warehouse.locations_count.toLocaleString("es-AR")}
                      </TableCell>
                      <TableCell className="px-4 py-3">
                        <ActiveBadge active={warehouse.is_active} />
                      </TableCell>
                      <TableCell className="px-4 py-3 text-right">
                        <DropdownMenu>
                          <DropdownMenuTrigger asChild>
                            <Button
                              variant="ghost"
                              size="icon-sm"
                              aria-label={`Acciones para ${warehouse.code}`}
                            >
                              <MoreHorizontal aria-hidden="true" />
                            </Button>
                          </DropdownMenuTrigger>
                          <DropdownMenuContent align="end">
                            <DropdownMenuItem asChild>
                              <Link to={`/depositos/${warehouse.id}`}>
                                <Eye aria-hidden="true" />
                                Ver detalle
                              </Link>
                            </DropdownMenuItem>
                            {access.canManage && (
                              <>
                                <DropdownMenuItem onSelect={() => setEditing(warehouse)}>
                                  <Pencil aria-hidden="true" />
                                  Editar
                                </DropdownMenuItem>
                                <DropdownMenuItem
                                  variant={warehouse.is_active ? "destructive" : "default"}
                                  onSelect={() =>
                                    setConfirm(
                                      warehouseStatusRequest(warehouse, setActive.mutateAsync)
                                    )
                                  }
                                >
                                  {warehouse.is_active ? (
                                    <PowerOff aria-hidden="true" />
                                  ) : (
                                    <Power aria-hidden="true" />
                                  )}
                                  {warehouse.is_active ? "Desactivar" : "Reactivar"}
                                </DropdownMenuItem>
                              </>
                            )}
                          </DropdownMenuContent>
                        </DropdownMenu>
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

      <WarehouseFormDialog
        open={creating}
        onOpenChange={setCreating}
        onSaved={(warehouse) => void navigate(`/depositos/${warehouse.id}`)}
      />
      <WarehouseFormDialog
        open={editing !== null}
        onOpenChange={(open) => !open && setEditing(null)}
        warehouse={editing ?? undefined}
      />
      <ConfirmDialog request={confirm} onClose={() => setConfirm(null)} />
    </div>
  )
}
