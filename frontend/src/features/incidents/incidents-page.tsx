import { Plus, Settings, TriangleAlert } from "lucide-react"
import { Link, useSearchParams } from "react-router"

import { EmptyState, QueryError, TableSkeletonRows } from "@/components/data-states"
import { FilterSelect } from "@/components/filter-select"
import { IncidentPriorityBadge, IncidentStatusBadge } from "@/components/incident-badges"
import { PageHeader } from "@/components/page-header"
import { PaginationBar } from "@/components/pagination-bar"
import { SearchInput } from "@/components/search-input"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardFooter, CardHeader } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { useCustomerOptions, useCustomerScope } from "@/features/customers/use-customers"
import {
  useIncidentAccess,
  useIncidentSummary,
  useIncidentTypeOptions,
  useIncidents,
} from "@/features/incidents/use-incidents"
import { DateFilter } from "@/features/movements/date-filter"
import { useWarehouseAccess, useWarehouseOptions } from "@/features/warehouses/use-warehouses"
import { useListSearchParams } from "@/hooks/use-list-params"
import { usePageClamp } from "@/hooks/use-page-clamp"
import { optionsFrom } from "@/lib/catalog-labels"
import { enumFilter } from "@/lib/filters"
import { formatDateTime, pluralize } from "@/lib/format"
import {
  INCIDENT_PRIORITY_LABELS,
  INCIDENT_RELATED_LABELS,
  INCIDENT_STATUS_LABELS,
} from "@/lib/incident-labels"
import { cn } from "@/lib/utils"
import {
  INCIDENT_PRIORITIES,
  INCIDENT_STATUSES,
  type IncidentPriority,
  type IncidentStatus,
  type IncidentSummary,
} from "@/types/incidents"

export const INCIDENTS_PAGE_SIZE = 20
const STATUS_OPTIONS = optionsFrom(INCIDENT_STATUS_LABELS, INCIDENT_STATUSES)
const PRIORITY_OPTIONS = optionsFrom(INCIDENT_PRIORITY_LABELS, INCIDENT_PRIORITIES)

const VIEWS = ["abiertas", "mias", "todas"] as const
type View = (typeof VIEWS)[number]

function parseView(raw: string | null): View {
  return VIEWS.includes(raw as View) ? (raw as View) : "abiertas"
}

function SummaryCard({
  label,
  count,
  active,
  onClick,
}: {
  label: string
  count: number
  active: boolean
  onClick: () => void
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      aria-label={`${label}: ${count}`}
      className={cn(
        "flex min-w-28 flex-col items-start gap-1 rounded-lg border bg-card px-3 py-2 text-left transition-colors hover:bg-muted/50",
        active && "border-primary bg-muted"
      )}
    >
      <span className="text-xs text-muted-foreground">{label}</span>
      <span className="text-xl font-semibold tabular-nums">{count}</span>
    </button>
  )
}

function SummaryPanel({
  summary,
  status,
  priority,
  onStatus,
  onPriority,
}: {
  summary: IncidentSummary
  status: string
  priority: string
  onStatus: (value: string) => void
  onPriority: (value: string) => void
}) {
  return (
    <div className="flex flex-col gap-3" role="region" aria-label="Resumen de incidencias">
      <div className="flex flex-wrap gap-2" role="group" aria-label="Por estado">
        {INCIDENT_STATUSES.map((value: IncidentStatus) => (
          <SummaryCard
            key={value}
            label={INCIDENT_STATUS_LABELS[value]}
            count={summary.by_status?.[value] ?? 0}
            active={status === value}
            onClick={() => onStatus(status === value ? "" : value)}
          />
        ))}
      </div>
      <div className="flex flex-wrap gap-2" role="group" aria-label="Por prioridad">
        {INCIDENT_PRIORITIES.map((value: IncidentPriority) => (
          <SummaryCard
            key={value}
            label={`Prioridad ${INCIDENT_PRIORITY_LABELS[value].toLowerCase()}`}
            count={summary.by_priority?.[value] ?? 0}
            active={priority === value}
            onClick={() => onPriority(priority === value ? "" : value)}
          />
        ))}
      </div>
    </div>
  )
}

export function IncidentsPage() {
  const scope = useCustomerScope()
  const access = useIncidentAccess()
  const warehouseAccess = useWarehouseAccess()
  const [searchParams, setSearchParams] = useSearchParams()
  const view = parseView(searchParams.get("vista"))
  const list = useListSearchParams([
    "situacion",
    "tipo",
    "prioridad",
    "cliente",
    "deposito",
    "desde",
    "hasta",
  ] as const)
  const { update, filters } = list
  const customers = useCustomerOptions({ enabled: scope.canChooseCustomer })
  const warehouses = useWarehouseOptions({ enabled: warehouseAccess.canRead })
  const types = useIncidentTypeOptions()
  const summary = useIncidentSummary()

  const { data, error, isPending, isError, isFetching, isPlaceholderData, refetch } = useIncidents({
    page: list.page,
    page_size: INCIDENTS_PAGE_SIZE,
    q: list.q || undefined,
    status: enumFilter(filters.situacion, INCIDENT_STATUSES),
    priority: enumFilter(filters.prioridad, INCIDENT_PRIORITIES),
    type_id: filters.tipo || undefined,
    customer_id: filters.cliente || undefined,
    warehouse_id: filters.deposito || undefined,
    date_from: filters.desde || undefined,
    date_to: filters.hasta || undefined,
    open_only: view === "abiertas" ? true : undefined,
    mine: view === "mias" ? true : undefined,
  })
  usePageClamp(data, isPlaceholderData, list.page, (page) => update({ page }))
  const items = data?.items ?? []
  const showCustomer = !scope.isExternal || scope.canChooseCustomer

  const changeView = (next: string) => {
    setSearchParams(
      (previous) => {
        const params = new URLSearchParams(previous)
        if (next === "abiertas") params.delete("vista")
        else params.set("vista", next)
        params.delete("pagina")
        return params
      },
      { replace: true }
    )
  }

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Incidencias"
        description="Faltantes, daños, errores y demoras: seguimiento hasta su resolución y cierre."
        actions={
          <>
            {access.canConfigure && (
              <Button variant="outline" asChild>
                <Link to="/incidencias/tipos">
                  <Settings aria-hidden="true" />
                  Tipos de incidencia
                </Link>
              </Button>
            )}
            {access.canCreate && (
              <Button asChild>
                <Link to="/incidencias/nueva">
                  <Plus aria-hidden="true" />
                  Reportar incidencia
                </Link>
              </Button>
            )}
          </>
        }
      />
      {summary.isPending ? (
        <Skeleton className="h-24 w-full" aria-label="Cargando resumen" />
      ) : summary.isError ? (
        <QueryError
          title="No se pudo cargar el resumen."
          error={summary.error}
          onRetry={() => void summary.refetch()}
          retrying={summary.isFetching}
        />
      ) : (
        <SummaryPanel
          summary={summary.data}
          status={filters.situacion}
          priority={filters.prioridad}
          onStatus={(situacion) => update({ filters: { situacion } })}
          onPriority={(prioridad) => update({ filters: { prioridad } })}
        />
      )}
      <Card className="gap-0 py-0">
        <CardHeader className="flex flex-col gap-3 border-b px-4 py-4 [.border-b]:pb-4">
          <Tabs value={view} onValueChange={changeView}>
            <TabsList aria-label="Vista de incidencias">
              <TabsTrigger value="abiertas">Abiertas</TabsTrigger>
              <TabsTrigger value="mias">Mías</TabsTrigger>
              <TabsTrigger value="todas">Todas</TabsTrigger>
            </TabsList>
          </Tabs>
          <div className="flex w-full flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
            <SearchInput
              label="Buscar incidencias"
              placeholder="Número o título…"
              value={list.q}
              onSearch={(q) => update({ q })}
              className="sm:max-w-sm"
            />
            <FilterSelect
              label="Filtrar por estado"
              allLabel="Todos los estados"
              value={filters.situacion}
              options={STATUS_OPTIONS}
              onChange={(situacion) => update({ filters: { situacion } })}
            />
            <FilterSelect
              label="Filtrar por tipo"
              allLabel="Todos los tipos"
              value={filters.tipo}
              options={types.options}
              onChange={(tipo) => update({ filters: { tipo } })}
            />
            <FilterSelect
              label="Filtrar por prioridad"
              allLabel="Todas las prioridades"
              value={filters.prioridad}
              options={PRIORITY_OPTIONS}
              onChange={(prioridad) => update({ filters: { prioridad } })}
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
            {warehouseAccess.canRead && (
              <FilterSelect
                label="Filtrar por depósito"
                allLabel="Todos los depósitos"
                value={filters.deposito}
                options={warehouses.options}
                onChange={(deposito) => update({ filters: { deposito } })}
              />
            )}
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
          </div>
          {data && (
            <p className="text-sm text-muted-foreground">
              {pluralize(data.total, "incidencia", "incidencias")}
            </p>
          )}
        </CardHeader>
        <CardContent className="px-0">
          {isPending && (
            <span role="status" className="sr-only">
              Cargando incidencias…
            </span>
          )}
          {isError ? (
            <div className="p-4">
              <QueryError
                title="No se pudieron cargar las incidencias."
                error={error}
                onRetry={() => void refetch()}
                retrying={isFetching}
              />
            </div>
          ) : !isPending && items.length === 0 ? (
            <EmptyState
              icon={list.hasFilters || view !== "todas" ? undefined : TriangleAlert}
              title={
                list.hasFilters
                  ? "No hay incidencias que coincidan con los filtros."
                  : view === "abiertas"
                    ? "No hay incidencias abiertas."
                    : view === "mias"
                      ? "No tenés incidencias asignadas ni reportadas."
                      : "Todavía no hay incidencias."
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
              aria-label="Incidencias"
              aria-busy={isPending || isPlaceholderData}
              className={cn(isPlaceholderData && "opacity-60 transition-opacity")}
            >
              <TableHeader className="bg-muted/40">
                <TableRow className="hover:bg-transparent">
                  <TableHead className="px-4">Incidencia</TableHead>
                  <TableHead className="hidden px-4 md:table-cell">Tipo</TableHead>
                  {showCustomer && (
                    <TableHead className="hidden px-4 lg:table-cell">Cliente</TableHead>
                  )}
                  <TableHead className="hidden px-4 lg:table-cell">Responsable</TableHead>
                  <TableHead className="px-4">Prioridad</TableHead>
                  <TableHead className="px-4">Estado</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {isPending ? (
                  <TableSkeletonRows columns={showCustomer ? 6 : 5} />
                ) : (
                  items.map((incident) => (
                    <TableRow key={incident.id}>
                      <TableCell className="px-4 py-3">
                        <div className="flex min-w-0 flex-col gap-0.5">
                          <Link
                            to={`/incidencias/${incident.id}`}
                            className="font-mono font-medium hover:underline"
                          >
                            {incident.number}
                          </Link>
                          <span className="max-w-72 truncate text-sm">{incident.title}</span>
                          <span className="text-xs text-muted-foreground">
                            {incident.related
                              ? `${INCIDENT_RELATED_LABELS[incident.related.type] ?? incident.related.type}${incident.related.number ? ` ${incident.related.number}` : ""} · `
                              : ""}
                            {formatDateTime(incident.created_at)}
                          </span>
                        </div>
                      </TableCell>
                      <TableCell className="hidden max-w-48 truncate px-4 py-3 md:table-cell">
                        {incident.type.name}
                      </TableCell>
                      {showCustomer && (
                        <TableCell className="hidden max-w-48 truncate px-4 py-3 lg:table-cell">
                          {incident.customer_name}
                        </TableCell>
                      )}
                      <TableCell className="hidden max-w-40 truncate px-4 py-3 lg:table-cell">
                        {incident.assignee?.full_name ?? (
                          <span className="text-muted-foreground">Sin asignar</span>
                        )}
                      </TableCell>
                      <TableCell className="px-4 py-3">
                        <IncidentPriorityBadge priority={incident.priority} />
                      </TableCell>
                      <TableCell className="px-4 py-3">
                        <IncidentStatusBadge status={incident.status} />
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
    </div>
  )
}
