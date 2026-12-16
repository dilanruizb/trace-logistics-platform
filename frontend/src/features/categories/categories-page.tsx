import { FolderTree, List, MoreHorizontal, Pencil, Plus, Power, PowerOff } from "lucide-react"
import { useState } from "react"

import { ActiveBadge } from "@/components/active-badge"
import { ConfirmDialog, type ConfirmRequest } from "@/components/confirm-dialog"
import { EmptyState, QueryError, TableSkeletonRows } from "@/components/data-states"
import { FilterSelect } from "@/components/filter-select"
import { PageHeader } from "@/components/page-header"
import { PaginationBar } from "@/components/pagination-bar"
import { SearchInput } from "@/components/search-input"
import { StatusFilter } from "@/components/status-filter"
import { ToneBadge } from "@/components/status-badge"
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
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { useAuth } from "@/features/auth/auth-context"
import { Can } from "@/features/auth/can"
import { CategoryFormDialog } from "@/features/categories/category-form-dialog"
import { categoryStatusRequest } from "@/features/categories/category-status"
import { CategoryTree } from "@/features/categories/category-tree"
import { useCategories, useSetCategoryActive } from "@/features/categories/use-categories"
import { useCustomerOptions, useCustomerScope } from "@/features/customers/use-customers"
import { useListSearchParams } from "@/hooks/use-list-params"
import { usePageClamp } from "@/hooks/use-page-clamp"
import { pluralize } from "@/lib/format"
import { cn } from "@/lib/utils"
import type { Category, CategoryScope } from "@/types/categories"

export const CATEGORIES_PAGE_SIZE = 20
const COLUMN_COUNT = 5

const SCOPE_OPTIONS = [
  { value: "general", label: "Generales" },
  { value: "customer", label: "De clientes" },
]

export function CategoriesPage() {
  const { hasPermission } = useAuth()
  const canManage = hasPermission("categories.manage")
  const scope = useCustomerScope()
  const list = useListSearchParams(["cliente", "ambito"] as const)
  const { update } = list
  const [view, setView] = useState<"list" | "tree">("list")
  const customerId = list.filters.cliente || undefined
  const scopeFilter = (list.filters.ambito || undefined) as CategoryScope | undefined

  const customers = useCustomerOptions({ enabled: scope.canChooseCustomer })
  const { data, error, isPending, isError, isFetching, isPlaceholderData, refetch } = useCategories(
    {
      page: list.page,
      page_size: CATEGORIES_PAGE_SIZE,
      q: list.q || undefined,
      customer_id: customerId,
      scope: scopeFilter,
      is_active: list.isActive,
    },
    { enabled: view === "list" }
  )
  const setActive = useSetCategoryActive()
  const [creating, setCreating] = useState(false)
  const [editing, setEditing] = useState<Category | null>(null)
  const [confirm, setConfirm] = useState<ConfirmRequest | null>(null)

  usePageClamp(data, isPlaceholderData, list.page, (page) => update({ page }))

  const renderActions = (category: Category) =>
    canManage ? (
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="ghost" size="icon-sm" aria-label={`Acciones para ${category.name}`}>
            <MoreHorizontal aria-hidden="true" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          <DropdownMenuItem onSelect={() => setEditing(category)}>
            <Pencil aria-hidden="true" />
            Editar
          </DropdownMenuItem>
          <DropdownMenuItem
            variant={category.is_active ? "destructive" : "default"}
            onSelect={() => setConfirm(categoryStatusRequest(category, setActive.mutateAsync))}
          >
            {category.is_active ? <PowerOff aria-hidden="true" /> : <Power aria-hidden="true" />}
            {category.is_active ? "Desactivar" : "Reactivar"}
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    ) : null

  const items = data?.items ?? []

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Categorías"
        description="Clasificación de productos: categorías generales y propias de cada cliente."
        actions={
          <Can permission="categories.manage">
            <Button onClick={() => setCreating(true)}>
              <Plus aria-hidden="true" />
              Nueva categoría
            </Button>
          </Can>
        }
      />

      <Card className="gap-0 py-0">
        <CardHeader className="flex flex-col gap-3 border-b px-4 py-4 [.border-b]:pb-4">
          <div className="flex w-full flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
            <div className="flex w-full flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
              {view === "list" && (
                <SearchInput
                  label="Buscar categorías"
                  placeholder="Buscar por nombre…"
                  value={list.q}
                  onSearch={(q) => update({ q })}
                />
              )}
              {scope.canChooseCustomer && (
                <FilterSelect
                  label="Filtrar por cliente"
                  allLabel="Todos los clientes"
                  value={list.filters.cliente}
                  options={customers.options}
                  onChange={(cliente) => update({ filters: { cliente } })}
                />
              )}
              {view === "list" && (
                <FilterSelect
                  label="Filtrar por ámbito"
                  allLabel="Todos los ámbitos"
                  value={list.filters.ambito}
                  options={SCOPE_OPTIONS}
                  onChange={(ambito) => update({ filters: { ambito } })}
                />
              )}
              <StatusFilter value={list.status} onChange={(status) => update({ status })} />
            </div>
            <Tabs value={view} onValueChange={(value) => setView(value as "list" | "tree")}>
              <TabsList aria-label="Vista">
                <TabsTrigger value="list">
                  <List aria-hidden="true" />
                  Lista
                </TabsTrigger>
                <TabsTrigger value="tree">
                  <FolderTree aria-hidden="true" />
                  Árbol
                </TabsTrigger>
              </TabsList>
            </Tabs>
          </div>
          {view === "list" && data && (
            <p className="text-sm text-muted-foreground">
              {pluralize(data.total, "categoría", "categorías")}
            </p>
          )}
        </CardHeader>

        <CardContent className="px-0">
          {view === "tree" ? (
            <CategoryTree
              customerId={customerId}
              isActive={list.isActive}
              renderActions={renderActions}
            />
          ) : isError ? (
            <div className="p-4">
              <QueryError
                title="No se pudieron cargar las categorías."
                error={error}
                onRetry={() => void refetch()}
                retrying={isFetching}
              />
            </div>
          ) : !isPending && items.length === 0 ? (
            <EmptyState
              icon={list.hasFilters ? undefined : FolderTree}
              title={
                list.hasFilters
                  ? "No hay categorías que coincidan con los filtros."
                  : "Todavía no hay categorías."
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
              aria-label="Categorías"
              aria-busy={isPending || isPlaceholderData}
              className={cn(isPlaceholderData && "opacity-60 transition-opacity")}
            >
              <TableHeader className="bg-muted/40">
                <TableRow className="hover:bg-transparent">
                  <TableHead className="px-4">Categoría</TableHead>
                  <TableHead className="px-4">Ámbito</TableHead>
                  <TableHead className="hidden px-4 md:table-cell">Subcategorías</TableHead>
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
                  items.map((category) => (
                    <TableRow key={category.id}>
                      <TableCell className="px-4 py-3">
                        <div className="flex flex-col gap-0.5">
                          <span className="font-medium">{category.name}</span>
                          {category.depth > 0 && (
                            <span className="text-xs text-muted-foreground">{category.path}</span>
                          )}
                        </div>
                      </TableCell>
                      <TableCell className="px-4 py-3">
                        {category.customer_id === null ? (
                          <ToneBadge tone="info">General</ToneBadge>
                        ) : (
                          <span className="max-w-56 truncate">{category.customer_name}</span>
                        )}
                      </TableCell>
                      <TableCell className="hidden px-4 py-3 text-muted-foreground md:table-cell">
                        {category.children_count}
                      </TableCell>
                      <TableCell className="px-4 py-3">
                        <ActiveBadge active={category.is_active} />
                      </TableCell>
                      <TableCell className="px-4 py-3 text-right">
                        {renderActions(category)}
                      </TableCell>
                    </TableRow>
                  ))
                )}
              </TableBody>
            </Table>
          )}
        </CardContent>

        {view === "list" && data && !isError && data.total > 0 && (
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

      <CategoryFormDialog open={creating} onOpenChange={setCreating} />
      <CategoryFormDialog
        open={editing !== null}
        onOpenChange={(open) => !open && setEditing(null)}
        category={editing ?? undefined}
      />
      <ConfirmDialog request={confirm} onClose={() => setConfirm(null)} />
    </div>
  )
}
