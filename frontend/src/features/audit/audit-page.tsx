import { ScrollText, ShieldCheck } from "lucide-react"
import { useSearchParams } from "react-router"

import { EmptyState, QueryError, TableSkeletonRows } from "@/components/data-states"
import { FilterSelect } from "@/components/filter-select"
import { PageHeader } from "@/components/page-header"
import { PaginationBar } from "@/components/pagination-bar"
import { SearchInput } from "@/components/search-input"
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
import { AuditDetailSheet } from "@/features/audit/audit-detail-sheet"
import { IntegrityResultAlert } from "@/features/audit/integrity-result"
import {
  useAuditAccess,
  useAuditEntityTypes,
  useAuditEvents,
  useVerifyIntegrity,
} from "@/features/audit/use-audit"
import { useAuth } from "@/features/auth/auth-context"
import { useCustomerOptions, useCustomerScope } from "@/features/customers/use-customers"
import { DateFilter } from "@/features/movements/date-filter"
import { useUsers } from "@/features/users/use-users"
import { useListSearchParams } from "@/hooks/use-list-params"
import { usePageClamp } from "@/hooks/use-page-clamp"
import { describeApiError } from "@/lib/api-errors"
import { AUDIT_OPERATION_LABELS, AUDIT_SOURCE_LABELS } from "@/lib/audit-labels"
import { optionsFrom } from "@/lib/catalog-labels"
import { enumFilter } from "@/lib/filters"
import { formatDateTime, pluralize } from "@/lib/format"
import { cn } from "@/lib/utils"
import { AUDIT_OPERATIONS, AUDIT_SOURCES } from "@/types/audit"

export const AUDIT_PAGE_SIZE = 25
const OPERATION_OPTIONS = optionsFrom(AUDIT_OPERATION_LABELS, AUDIT_OPERATIONS)
const SOURCE_OPTIONS = optionsFrom(AUDIT_SOURCE_LABELS, AUDIT_SOURCES)

/** Filtro de actor: lista de usuarios si hay `users.read`; si no, el identificador (UUID). */
function ActorFilter({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const { hasPermission } = useAuth()
  return hasPermission("users.read") ? (
    <ActorSelect value={value} onChange={onChange} />
  ) : (
    <SearchInput
      label="Filtrar por identificador de actor"
      placeholder="ID del actor…"
      value={value}
      onSearch={onChange}
      className="sm:max-w-48"
    />
  )
}

function ActorSelect({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const users = useUsers({ page: 1, page_size: 100 })
  const options = (users.data?.items ?? []).map((user) => ({
    value: user.id,
    label: user.full_name,
  }))
  return (
    <FilterSelect
      label="Filtrar por actor"
      allLabel="Todos los actores"
      value={value}
      options={options}
      onChange={onChange}
    />
  )
}

export function AuditPage() {
  const scope = useCustomerScope()
  const access = useAuditAccess()
  const entityTypes = useAuditEntityTypes()
  const customers = useCustomerOptions({ enabled: scope.canChooseCustomer })
  const [searchParams, setSearchParams] = useSearchParams()
  const selected = searchParams.get("evento")
  const list = useListSearchParams([
    "entidad",
    "id",
    "actor",
    "cliente",
    "tipo",
    "operacion",
    "origen",
    "desde",
    "hasta",
    "solicitud",
  ] as const)
  const { update, filters } = list
  const verify = useVerifyIntegrity()

  const { data, error, isPending, isError, isFetching, isPlaceholderData, refetch } =
    useAuditEvents({
      page: list.page,
      page_size: AUDIT_PAGE_SIZE,
      q: list.q || undefined,
      entity_type: filters.entidad || undefined,
      entity_id: filters.id || undefined,
      actor_id: filters.actor || undefined,
      customer_id: filters.cliente || undefined,
      event_type: filters.tipo || undefined,
      operation: enumFilter(filters.operacion, AUDIT_OPERATIONS),
      source: enumFilter(filters.origen, AUDIT_SOURCES),
      date_from: filters.desde || undefined,
      date_to: filters.hasta || undefined,
      request_id: filters.solicitud || undefined,
    })
  usePageClamp(data, isPlaceholderData, list.page, (page) => update({ page }))
  const items = data?.items ?? []

  const selectEvent = (auditId: string | null) =>
    setSearchParams(
      (previous) => {
        const params = new URLSearchParams(previous)
        if (auditId) params.set("evento", auditId)
        else params.delete("evento")
        return params
      },
      { replace: true }
    )

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Auditoría"
        description="Registro inmutable de los cambios de negocio, con actor, origen y verificación de integridad."
        actions={
          access.canVerify && (
            <Button
              variant="outline"
              disabled={verify.isPending}
              onClick={() =>
                verify.mutate({
                  entity_type: filters.entidad || undefined,
                  entity_id: filters.entidad && filters.id ? filters.id : undefined,
                })
              }
            >
              <ShieldCheck aria-hidden="true" />
              {verify.isPending
                ? "Verificando…"
                : filters.entidad && filters.id
                  ? "Verificar integridad de la entidad"
                  : "Verificar integridad reciente"}
            </Button>
          )
        }
      />
      {verify.isError && (
        <div
          role="alert"
          className="rounded-md border border-destructive/30 p-3 text-sm text-destructive"
        >
          No se pudo verificar la integridad. {describeApiError(verify.error)}
        </div>
      )}
      {verify.data && (
        <IntegrityResultAlert
          result={verify.data}
          scope={filters.entidad && filters.id ? "de la entidad" : "más recientes"}
        />
      )}
      <Card className="gap-0 py-0">
        <CardHeader className="flex flex-col gap-3 border-b px-4 py-4 [.border-b]:pb-4">
          <div className="flex w-full flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
            <SearchInput
              label="Buscar en la auditoría"
              placeholder="Buscar…"
              value={list.q}
              onSearch={(q) => update({ q })}
              className="sm:max-w-xs"
            />
            <FilterSelect
              label="Filtrar por entidad"
              allLabel="Todas las entidades"
              value={filters.entidad}
              options={entityTypes.options}
              onChange={(entidad) => update({ filters: { entidad } })}
            />
            <SearchInput
              label="Filtrar por identificador de entidad"
              placeholder="ID de la entidad…"
              value={filters.id}
              onSearch={(id) => update({ filters: { id } })}
              className="sm:max-w-56"
            />
            <ActorFilter
              value={filters.actor}
              onChange={(actor) => update({ filters: { actor } })}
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
            <SearchInput
              label="Filtrar por tipo de evento"
              placeholder="Tipo de evento (p. ej. orders.updated)…"
              value={filters.tipo}
              onSearch={(tipo) => update({ filters: { tipo } })}
              className="sm:max-w-64"
            />
            <FilterSelect
              label="Filtrar por operación"
              allLabel="Todas las operaciones"
              value={filters.operacion}
              options={OPERATION_OPTIONS}
              onChange={(operacion) => update({ filters: { operacion } })}
            />
            <FilterSelect
              label="Filtrar por origen"
              allLabel="Todos los orígenes"
              value={filters.origen}
              options={SOURCE_OPTIONS}
              onChange={(origen) => update({ filters: { origen } })}
            />
            <SearchInput
              label="Filtrar por solicitud"
              placeholder="ID de solicitud…"
              value={filters.solicitud}
              onSearch={(solicitud) => update({ filters: { solicitud } })}
              className="sm:max-w-56"
            />
            <DateFilter
              label="Desde"
              value={filters.desde}
              onChange={(desde) => update({ filters: { desde } })}
            />
            <DateFilter
              label="Hasta"
              value={filters.hasta}
              onChange={(hasta) => update({ filters: { hasta } })}
            />
            {list.hasFilters && (
              <Button variant="outline" size="sm" onClick={list.clearFilters}>
                Limpiar filtros
              </Button>
            )}
          </div>
          {data && (
            <p className="text-sm text-muted-foreground">
              {pluralize(data.total, "evento", "eventos")}
            </p>
          )}
        </CardHeader>
        <CardContent className="px-0">
          {isPending && (
            <span role="status" className="sr-only">
              Cargando eventos de auditoría…
            </span>
          )}
          {isError ? (
            <div className="p-4">
              <QueryError
                title="No se pudieron cargar los eventos de auditoría."
                error={error}
                onRetry={() => void refetch()}
                retrying={isFetching}
              />
            </div>
          ) : !isPending && items.length === 0 ? (
            <EmptyState
              icon={list.hasFilters ? undefined : ScrollText}
              title={
                list.hasFilters
                  ? "No hay eventos que coincidan con los filtros."
                  : "Todavía no hay eventos de auditoría."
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
              aria-label="Eventos de auditoría"
              aria-busy={isPending || isPlaceholderData}
              className={cn(isPlaceholderData && "opacity-60 transition-opacity")}
            >
              <TableHeader className="bg-muted/40">
                <TableRow className="hover:bg-transparent">
                  <TableHead className="px-4">Fecha</TableHead>
                  <TableHead className="px-4">Evento</TableHead>
                  <TableHead className="hidden px-4 md:table-cell">Entidad</TableHead>
                  <TableHead className="hidden px-4 lg:table-cell">Actor</TableHead>
                  <TableHead className="hidden px-4 lg:table-cell">Origen</TableHead>
                  <TableHead className="px-4">Operación</TableHead>
                  <TableHead className="px-4">
                    <span className="sr-only">Acciones</span>
                  </TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {isPending ? (
                  <TableSkeletonRows columns={7} />
                ) : (
                  items.map((event) => (
                    <TableRow key={event.audit_id}>
                      <TableCell className="px-4 py-3 text-sm whitespace-nowrap">
                        {formatDateTime(event.occurred_at)}
                      </TableCell>
                      <TableCell className="px-4 py-3">
                        <div className="flex flex-col gap-0.5">
                          <span className="font-mono text-xs">{event.event_type}</span>
                          {event.status_to && (
                            <span className="text-xs text-muted-foreground">
                              {event.status_from ? `${event.status_from} → ` : ""}
                              {event.status_to}
                            </span>
                          )}
                        </div>
                      </TableCell>
                      <TableCell className="hidden px-4 py-3 md:table-cell">
                        <div className="flex flex-col gap-0.5">
                          <span>{entityTypes.labelOf(event.entity_type)}</span>
                          <span className="font-mono text-xs text-muted-foreground">
                            {event.entity_id.slice(0, 8)}
                          </span>
                        </div>
                      </TableCell>
                      <TableCell className="hidden max-w-40 truncate px-4 py-3 lg:table-cell">
                        {event.actor?.full_name ?? (
                          <span className="text-muted-foreground">
                            {event.actor_type === "SYSTEM"
                              ? "Sistema"
                              : (event.actor_user_id ?? "—")}
                          </span>
                        )}
                      </TableCell>
                      <TableCell className="hidden px-4 py-3 lg:table-cell">
                        {AUDIT_SOURCE_LABELS[event.source] ?? event.source}
                      </TableCell>
                      <TableCell className="px-4 py-3">
                        <ToneBadge tone={event.operation === "INSERT" ? "success" : "info"}>
                          {AUDIT_OPERATION_LABELS[event.operation] ?? event.operation}
                        </ToneBadge>
                      </TableCell>
                      <TableCell className="px-4 py-3 text-right">
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => selectEvent(event.audit_id)}
                          aria-label={`Ver detalle del evento ${event.event_type} del ${formatDateTime(event.occurred_at)}`}
                        >
                          Ver detalle
                        </Button>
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
      <AuditDetailSheet
        auditId={selected}
        onClose={() => selectEvent(null)}
        entityLabel={entityTypes.labelOf}
      />
    </div>
  )
}
