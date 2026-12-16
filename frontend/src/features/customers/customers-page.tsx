import { Building2, Eye, MoreHorizontal, Pencil, Plus, Power, PowerOff } from "lucide-react"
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
import { useAuth } from "@/features/auth/auth-context"
import { Can } from "@/features/auth/can"
import { CustomerFormDialog } from "@/features/customers/customer-form-dialog"
import { customerStatusRequest } from "@/features/customers/customer-status"
import { useCustomers, useSetCustomerActive } from "@/features/customers/use-customers"
import { useListSearchParams } from "@/hooks/use-list-params"
import { usePageClamp } from "@/hooks/use-page-clamp"
import { formatDate, pluralize } from "@/lib/format"
import { cn } from "@/lib/utils"
import type { Customer } from "@/types/customers"

export const CUSTOMERS_PAGE_SIZE = 20
const COLUMN_COUNT = 7

interface RowProps {
  customer: Customer
  onEdit: (customer: Customer) => void
  onToggle: (customer: Customer) => void
}

function CustomerRow({ customer, onEdit, onToggle }: RowProps) {
  const { hasPermission } = useAuth()
  const canEdit = hasPermission("customers.update")
  const canToggle = hasPermission("customers.disable")
  const location = [customer.city, customer.province, customer.country_code]
    .filter(Boolean)
    .join(", ")

  return (
    <TableRow>
      <TableCell className="px-4 py-3">
        <div className="flex items-center gap-3">
          <span
            className="flex size-8 shrink-0 items-center justify-center rounded-md border bg-muted/50 text-muted-foreground"
            aria-hidden="true"
          >
            <Building2 className="size-4" />
          </span>
          <div className="flex min-w-0 flex-col">
            <Link
              to={`/clientes/${customer.id}`}
              className="max-w-72 truncate font-medium hover:underline"
            >
              {customer.business_name}
            </Link>
            {customer.trade_name && (
              <span className="max-w-72 truncate text-xs text-muted-foreground">
                {customer.trade_name}
              </span>
            )}
          </div>
        </div>
      </TableCell>
      <TableCell className="px-4 py-3 font-mono text-xs">{customer.tax_identifier}</TableCell>
      <TableCell className="hidden px-4 py-3 md:table-cell">
        <div className="flex flex-col gap-0.5">
          <span className={cn("truncate", !customer.email && "text-muted-foreground")}>
            {customer.email ?? "Sin email"}
          </span>
          {customer.phone && (
            <span className="text-xs text-muted-foreground">{customer.phone}</span>
          )}
        </div>
      </TableCell>
      <TableCell className="hidden max-w-64 truncate px-4 py-3 text-muted-foreground xl:table-cell">
        {location || "—"}
      </TableCell>
      <TableCell className="px-4 py-3">
        <ActiveBadge active={customer.is_active} />
      </TableCell>
      <TableCell className="hidden px-4 py-3 text-muted-foreground lg:table-cell">
        {formatDate(customer.created_at)}
      </TableCell>
      <TableCell className="px-4 py-3 text-right">
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label={`Acciones para ${customer.business_name}`}
            >
              <MoreHorizontal aria-hidden="true" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuItem asChild>
              <Link to={`/clientes/${customer.id}`}>
                <Eye aria-hidden="true" />
                Ver detalle
              </Link>
            </DropdownMenuItem>
            {canEdit && (
              <DropdownMenuItem onSelect={() => onEdit(customer)}>
                <Pencil aria-hidden="true" />
                Editar
              </DropdownMenuItem>
            )}
            {canToggle && (
              <DropdownMenuItem
                variant={customer.is_active ? "destructive" : "default"}
                onSelect={() => onToggle(customer)}
              >
                {customer.is_active ? (
                  <PowerOff aria-hidden="true" />
                ) : (
                  <Power aria-hidden="true" />
                )}
                {customer.is_active ? "Desactivar" : "Reactivar"}
              </DropdownMenuItem>
            )}
          </DropdownMenuContent>
        </DropdownMenu>
      </TableCell>
    </TableRow>
  )
}

export function CustomersPage() {
  const navigate = useNavigate()
  const list = useListSearchParams()
  const { data, error, isPending, isError, isFetching, isPlaceholderData, refetch } = useCustomers({
    page: list.page,
    page_size: CUSTOMERS_PAGE_SIZE,
    q: list.q || undefined,
    is_active: list.isActive,
  })
  const { update } = list
  const setActive = useSetCustomerActive()
  const [creating, setCreating] = useState(false)
  const [editing, setEditing] = useState<Customer | null>(null)
  const [confirm, setConfirm] = useState<ConfirmRequest | null>(null)

  usePageClamp(data, isPlaceholderData, list.page, (page) => update({ page }))

  const items = data?.items ?? []

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Clientes"
        description="Clientes comerciales cuya mercadería se gestiona en TRACE."
        actions={
          <Can permission="customers.create">
            <Button onClick={() => setCreating(true)}>
              <Plus aria-hidden="true" />
              Nuevo cliente
            </Button>
          </Can>
        }
      />

      <Card className="gap-0 py-0">
        <CardHeader className="flex flex-col gap-3 border-b px-4 py-4 sm:flex-row sm:items-center sm:justify-between [.border-b]:pb-4">
          <div className="flex w-full flex-col gap-3 sm:flex-row sm:items-center">
            <SearchInput
              label="Buscar clientes"
              placeholder="Buscar por razón social, nombre comercial o CUIT…"
              value={list.q}
              onSearch={(q) => update({ q })}
            />
            <StatusFilter value={list.status} onChange={(status) => update({ status })} />
          </div>
          {data && (
            <p className="shrink-0 text-sm text-muted-foreground">
              {pluralize(data.total, "cliente", "clientes")}
            </p>
          )}
        </CardHeader>

        <CardContent className="px-0">
          {isPending && (
            <span role="status" className="sr-only">
              Cargando clientes…
            </span>
          )}
          {isError ? (
            <div className="p-4">
              <QueryError
                title="No se pudieron cargar los clientes."
                error={error}
                onRetry={() => void refetch()}
                retrying={isFetching}
              />
            </div>
          ) : !isPending && items.length === 0 ? (
            <EmptyState
              icon={list.hasFilters ? undefined : Building2}
              title={
                list.hasFilters
                  ? "No hay clientes que coincidan con la búsqueda."
                  : "Todavía no hay clientes registrados."
              }
              description={
                list.hasFilters ? "Probá con otros términos o quitá los filtros." : undefined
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
              aria-label="Clientes"
              aria-busy={isPending || isPlaceholderData}
              className={cn(isPlaceholderData && "opacity-60 transition-opacity")}
            >
              <TableHeader className="bg-muted/40">
                <TableRow className="hover:bg-transparent">
                  <TableHead className="px-4">Razón social</TableHead>
                  <TableHead className="px-4">Identificación fiscal</TableHead>
                  <TableHead className="hidden px-4 md:table-cell">Contacto</TableHead>
                  <TableHead className="hidden px-4 xl:table-cell">Ubicación</TableHead>
                  <TableHead className="px-4">Estado</TableHead>
                  <TableHead className="hidden px-4 lg:table-cell">Alta</TableHead>
                  <TableHead className="px-4">
                    <span className="sr-only">Acciones</span>
                  </TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {isPending ? (
                  <TableSkeletonRows columns={COLUMN_COUNT} />
                ) : (
                  items.map((customer) => (
                    <CustomerRow
                      key={customer.id}
                      customer={customer}
                      onEdit={setEditing}
                      onToggle={(c) => setConfirm(customerStatusRequest(c, setActive.mutateAsync))}
                    />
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

      <CustomerFormDialog
        open={creating}
        onOpenChange={setCreating}
        onSaved={(customer) => void navigate(`/clientes/${customer.id}`)}
      />
      <CustomerFormDialog
        open={editing !== null}
        onOpenChange={(open) => !open && setEditing(null)}
        customer={editing ?? undefined}
      />
      <ConfirmDialog request={confirm} onClose={() => setConfirm(null)} />
    </div>
  )
}
