import { Users } from "lucide-react"
import { useEffect } from "react"

import { ActiveBadge } from "@/components/active-badge"
import { EmptyState, QueryError, TableSkeletonRows } from "@/components/data-states"
import { PageHeader } from "@/components/page-header"
import { PaginationBar } from "@/components/pagination-bar"
import { SearchInput } from "@/components/search-input"
import { StatusFilter } from "@/components/status-filter"
import { Badge } from "@/components/ui/badge"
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
import { useUsers } from "@/features/users/use-users"
import { useListSearchParams } from "@/hooks/use-list-params"
import { formatDate, formatDateTime, initials, pluralize } from "@/lib/format"
import { cn } from "@/lib/utils"
import type { UserSummary } from "@/types/users"

export const USERS_PAGE_SIZE = 20
const COLUMN_COUNT = 6

function UserTypeCell({ user }: { user: UserSummary }) {
  if (user.user_type === "internal") {
    return (
      <div className="flex flex-col gap-0.5">
        <Badge variant="secondary" className="font-normal">
          Interno
        </Badge>
        <span className="text-xs text-muted-foreground">Operador logístico</span>
      </div>
    )
  }
  return (
    <div className="flex flex-col gap-0.5">
      <Badge variant="outline" className="font-normal">
        Externo
      </Badge>
      <span className="max-w-56 truncate text-xs text-muted-foreground">
        {user.customer_name ?? "Usuario de cliente"}
      </span>
    </div>
  )
}

function UserRow({ user }: { user: UserSummary }) {
  return (
    <TableRow>
      <TableCell className="px-4 py-3">
        <div className="flex items-center gap-3">
          <span
            className="flex size-8 shrink-0 items-center justify-center rounded-full bg-muted text-xs font-semibold text-muted-foreground"
            aria-hidden="true"
          >
            {initials(user.first_name, user.last_name)}
          </span>
          <div className="flex min-w-0 flex-col">
            <span className="truncate font-medium">{user.full_name}</span>
            <span className="truncate text-xs text-muted-foreground">{user.email}</span>
          </div>
        </div>
      </TableCell>
      <TableCell className="px-4 py-3">
        <UserTypeCell user={user} />
      </TableCell>
      <TableCell className="px-4 py-3">
        <ActiveBadge active={user.is_active} />
      </TableCell>
      <TableCell className="hidden px-4 py-3 md:table-cell">
        {user.is_verified ? (
          <span className="text-sm">Verificado</span>
        ) : (
          <span className="text-sm text-muted-foreground">Pendiente</span>
        )}
      </TableCell>
      <TableCell className="hidden px-4 py-3 text-muted-foreground lg:table-cell">
        {formatDateTime(user.last_login_at, "Nunca")}
      </TableCell>
      <TableCell className="hidden px-4 py-3 text-muted-foreground lg:table-cell">
        {formatDate(user.created_at)}
      </TableCell>
    </TableRow>
  )
}

export function UsersPage() {
  const list = useListSearchParams()
  const { data, error, isPending, isError, isFetching, isPlaceholderData, refetch } = useUsers({
    page: list.page,
    page_size: USERS_PAGE_SIZE,
    q: list.q || undefined,
    is_active: list.isActive,
  })
  const { update } = list

  // Si la página pedida quedó fuera de rango (p. ej. URL vieja), vuelve a la última disponible.
  useEffect(() => {
    if (data && !isPlaceholderData && data.pages > 0 && list.page > data.pages) {
      update({ page: data.pages })
    }
  }, [data, isPlaceholderData, list.page, update])

  const items = data?.items ?? []

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Usuarios"
        description="Cuentas con acceso a TRACE: operadores internos y usuarios de clientes."
      />

      <Card className="gap-0 py-0">
        <CardHeader className="flex flex-col gap-3 border-b px-4 py-4 sm:flex-row sm:items-center sm:justify-between [.border-b]:pb-4">
          <div className="flex w-full flex-col gap-3 sm:flex-row sm:items-center">
            <SearchInput
              label="Buscar usuarios"
              placeholder="Buscar por nombre o email…"
              value={list.q}
              onSearch={(q) => update({ q })}
            />
            <StatusFilter value={list.status} onChange={(status) => update({ status })} />
          </div>
          {data && (
            <p className="shrink-0 text-sm text-muted-foreground">
              {pluralize(data.total, "usuario", "usuarios")}
            </p>
          )}
        </CardHeader>

        <CardContent className="px-0">
          {isPending && (
            <span role="status" className="sr-only">
              Cargando usuarios…
            </span>
          )}
          {isError ? (
            <div className="p-4">
              <QueryError
                title="No se pudieron cargar los usuarios."
                error={error}
                onRetry={() => void refetch()}
                retrying={isFetching}
              />
            </div>
          ) : !isPending && items.length === 0 ? (
            <EmptyState
              icon={list.hasFilters ? undefined : Users}
              title={
                list.hasFilters
                  ? "No hay usuarios que coincidan con la búsqueda."
                  : "Todavía no hay usuarios registrados."
              }
              description={
                list.hasFilters ? "Probá con otros términos o quitá los filtros." : undefined
              }
              action={
                list.hasFilters ? (
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => update({ q: "", status: "all" })}
                  >
                    Limpiar filtros
                  </Button>
                ) : undefined
              }
            />
          ) : (
            <Table
              aria-label="Usuarios"
              aria-busy={isPending || isPlaceholderData}
              className={cn(isPlaceholderData && "opacity-60 transition-opacity")}
            >
              <TableHeader className="bg-muted/40">
                <TableRow className="hover:bg-transparent">
                  <TableHead className="px-4">Usuario</TableHead>
                  <TableHead className="px-4">Tipo</TableHead>
                  <TableHead className="px-4">Estado</TableHead>
                  <TableHead className="hidden px-4 md:table-cell">Email verificado</TableHead>
                  <TableHead className="hidden px-4 lg:table-cell">Último acceso</TableHead>
                  <TableHead className="hidden px-4 lg:table-cell">Alta</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {isPending ? (
                  <TableSkeletonRows columns={COLUMN_COUNT} />
                ) : (
                  items.map((user) => <UserRow key={user.id} user={user} />)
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
    </div>
  )
}
