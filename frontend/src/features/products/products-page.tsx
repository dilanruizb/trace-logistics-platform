import { Eye, MoreHorizontal, Package, Pencil, Plus, Power, PowerOff } from "lucide-react"
import { useState } from "react"
import { Link, useNavigate } from "react-router"

import { ActiveBadge } from "@/components/active-badge"
import { ConfirmDialog, type ConfirmRequest } from "@/components/confirm-dialog"
import { EmptyState, QueryError, TableSkeletonRows } from "@/components/data-states"
import { FilterSelect } from "@/components/filter-select"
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
import { useAuth } from "@/features/auth/auth-context"
import { Can } from "@/features/auth/can"
import { useCategoryOptions } from "@/features/categories/use-categories"
import { useCustomerOptions, useCustomerScope } from "@/features/customers/use-customers"
import { ProductFormDialog } from "@/features/products/product-form-dialog"
import { productStatusRequest } from "@/features/products/product-status"
import { useProducts, useSetProductActive } from "@/features/products/use-products"
import { useListSearchParams } from "@/hooks/use-list-params"
import { usePageClamp } from "@/hooks/use-page-clamp"
import { optionsFrom, TRACKING_LABELS, UNIT_LABELS } from "@/lib/catalog-labels"
import { pluralize } from "@/lib/format"
import { cn } from "@/lib/utils"
import { TRACKING_TYPES, type Product, type TrackingType } from "@/types/products"

export const PRODUCTS_PAGE_SIZE = 20
const COLUMN_COUNT = 7
const TRACKING_OPTIONS = optionsFrom(TRACKING_LABELS, TRACKING_TYPES)

export function ProductsPage() {
  const navigate = useNavigate()
  const { hasPermission } = useAuth()
  const scope = useCustomerScope()
  const list = useListSearchParams(["cliente", "categoria", "seguimiento"] as const)
  const { update, filters } = list
  const customers = useCustomerOptions({ enabled: scope.canChooseCustomer })
  const categories = useCategoryOptions({
    customerId: filters.cliente || undefined,
    onlyActive: false,
  })
  const tracking = TRACKING_TYPES.includes(filters.seguimiento as TrackingType)
    ? (filters.seguimiento as TrackingType)
    : undefined

  const { data, error, isPending, isError, isFetching, isPlaceholderData, refetch } = useProducts({
    page: list.page,
    page_size: PRODUCTS_PAGE_SIZE,
    q: list.q || undefined,
    customer_id: filters.cliente || undefined,
    category_id: filters.categoria || undefined,
    include_subcategories: filters.categoria ? true : undefined,
    tracking_type: tracking,
    is_active: list.isActive,
  })
  const setActive = useSetProductActive()
  const [creating, setCreating] = useState(false)
  const [editing, setEditing] = useState<Product | null>(null)
  const [confirm, setConfirm] = useState<ConfirmRequest | null>(null)

  usePageClamp(data, isPlaceholderData, list.page, (page) => update({ page }))

  const canEdit = hasPermission("products.update")
  const canToggle = hasPermission("products.disable")
  const items = data?.items ?? []

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Productos"
        description="Catálogo de productos de cada cliente, identificables por SKU y códigos."
        actions={
          <Can permission="products.create">
            <Button onClick={() => setCreating(true)}>
              <Plus aria-hidden="true" />
              Nuevo producto
            </Button>
          </Can>
        }
      />

      <Card className="gap-0 py-0">
        <CardHeader className="flex flex-col gap-3 border-b px-4 py-4 [.border-b]:pb-4">
          <div className="flex w-full flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
            <SearchInput
              label="Buscar productos"
              placeholder="SKU, nombre, marca, modelo o código…"
              value={list.q}
              onSearch={(q) => update({ q })}
            />
            {scope.canChooseCustomer && (
              <FilterSelect
                label="Filtrar por cliente"
                allLabel="Todos los clientes"
                value={filters.cliente}
                options={customers.options}
                onChange={(cliente) => update({ filters: { cliente, categoria: "" } })}
              />
            )}
            <FilterSelect
              label="Filtrar por categoría"
              allLabel="Todas las categorías"
              value={filters.categoria}
              options={categories.options}
              onChange={(categoria) => update({ filters: { categoria } })}
            />
            <FilterSelect
              label="Filtrar por seguimiento"
              allLabel="Todo seguimiento"
              value={filters.seguimiento}
              options={TRACKING_OPTIONS}
              onChange={(seguimiento) => update({ filters: { seguimiento } })}
            />
            <StatusFilter value={list.status} onChange={(status) => update({ status })} />
          </div>
          {data && (
            <p className="text-sm text-muted-foreground">
              {pluralize(data.total, "producto", "productos")}
            </p>
          )}
        </CardHeader>

        <CardContent className="px-0">
          {isPending && (
            <span role="status" className="sr-only">
              Cargando productos…
            </span>
          )}
          {isError ? (
            <div className="p-4">
              <QueryError
                title="No se pudieron cargar los productos."
                error={error}
                onRetry={() => void refetch()}
                retrying={isFetching}
              />
            </div>
          ) : !isPending && items.length === 0 ? (
            <EmptyState
              icon={list.hasFilters ? undefined : Package}
              title={
                list.hasFilters
                  ? "No hay productos que coincidan con los filtros."
                  : "Todavía no hay productos registrados."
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
              aria-label="Productos"
              aria-busy={isPending || isPlaceholderData}
              className={cn(isPlaceholderData && "opacity-60 transition-opacity")}
            >
              <TableHeader className="bg-muted/40">
                <TableRow className="hover:bg-transparent">
                  <TableHead className="px-4">Producto</TableHead>
                  <TableHead className="hidden px-4 md:table-cell">Cliente</TableHead>
                  <TableHead className="hidden px-4 lg:table-cell">Categoría</TableHead>
                  <TableHead className="hidden px-4 md:table-cell">Seguimiento</TableHead>
                  <TableHead className="hidden px-4 xl:table-cell">Unidad</TableHead>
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
                  items.map((product) => (
                    <TableRow key={product.id}>
                      <TableCell className="px-4 py-3">
                        <div className="flex min-w-0 flex-col gap-0.5">
                          <Link
                            to={`/productos/${product.id}`}
                            className="max-w-80 truncate font-medium hover:underline"
                          >
                            {product.name}
                          </Link>
                          <span className="font-mono text-xs text-muted-foreground">
                            {product.sku}
                          </span>
                        </div>
                      </TableCell>
                      <TableCell className="hidden max-w-56 truncate px-4 py-3 md:table-cell">
                        {product.customer_name}
                      </TableCell>
                      <TableCell className="hidden max-w-56 truncate px-4 py-3 text-muted-foreground lg:table-cell">
                        {product.category_path ?? "—"}
                      </TableCell>
                      <TableCell className="hidden px-4 py-3 md:table-cell">
                        {TRACKING_LABELS[product.tracking_type]}
                      </TableCell>
                      <TableCell className="hidden px-4 py-3 text-muted-foreground xl:table-cell">
                        {UNIT_LABELS[product.unit_of_measure] ?? product.unit_of_measure}
                      </TableCell>
                      <TableCell className="px-4 py-3">
                        <ActiveBadge active={product.is_active} />
                      </TableCell>
                      <TableCell className="px-4 py-3 text-right">
                        <DropdownMenu>
                          <DropdownMenuTrigger asChild>
                            <Button
                              variant="ghost"
                              size="icon-sm"
                              aria-label={`Acciones para ${product.sku}`}
                            >
                              <MoreHorizontal aria-hidden="true" />
                            </Button>
                          </DropdownMenuTrigger>
                          <DropdownMenuContent align="end">
                            <DropdownMenuItem asChild>
                              <Link to={`/productos/${product.id}`}>
                                <Eye aria-hidden="true" />
                                Ver detalle
                              </Link>
                            </DropdownMenuItem>
                            {canEdit && (
                              <DropdownMenuItem onSelect={() => setEditing(product)}>
                                <Pencil aria-hidden="true" />
                                Editar
                              </DropdownMenuItem>
                            )}
                            {canToggle && (
                              <DropdownMenuItem
                                variant={product.is_active ? "destructive" : "default"}
                                onSelect={() =>
                                  setConfirm(productStatusRequest(product, setActive.mutateAsync))
                                }
                              >
                                {product.is_active ? (
                                  <PowerOff aria-hidden="true" />
                                ) : (
                                  <Power aria-hidden="true" />
                                )}
                                {product.is_active ? "Desactivar" : "Reactivar"}
                              </DropdownMenuItem>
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

      <ProductFormDialog
        open={creating}
        onOpenChange={setCreating}
        onSaved={(product) => void navigate(`/productos/${product.id}`)}
      />
      <ProductFormDialog
        open={editing !== null}
        onOpenChange={(open) => !open && setEditing(null)}
        product={editing ?? undefined}
      />
      <ConfirmDialog request={confirm} onClose={() => setConfirm(null)} />
    </div>
  )
}
