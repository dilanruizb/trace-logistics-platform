import { MapPin, Plus } from "lucide-react"
import { useState } from "react"
import { Link } from "react-router"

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
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { LocationActions } from "@/features/locations/location-actions"
import { LocationBlockBadges } from "@/features/locations/location-block-badges"
import { LocationFormDialog } from "@/features/locations/location-form-dialog"
import { useLocations } from "@/features/locations/use-locations"
import { useWarehouseAccess, useWarehouseOptions } from "@/features/warehouses/use-warehouses"
import { useListSearchParams } from "@/hooks/use-list-params"
import { usePageClamp } from "@/hooks/use-page-clamp"
import { optionsFrom } from "@/lib/catalog-labels"
import { pluralize } from "@/lib/format"
import { LOCATION_TYPE_LABELS, SPECIAL_PURPOSE_LABELS } from "@/lib/inventory-labels"
import { formatQuantity } from "@/lib/quantity"
import { cn } from "@/lib/utils"
import {
  LOCATION_TYPES,
  SPECIAL_PURPOSES,
  type Location,
  type LocationType,
  type SpecialPurpose,
} from "@/types/locations"

export const LOCATIONS_PAGE_SIZE = 20
const TYPE_OPTIONS = optionsFrom(LOCATION_TYPE_LABELS, LOCATION_TYPES)
const PURPOSE_OPTIONS = optionsFrom(SPECIAL_PURPOSE_LABELS, SPECIAL_PURPOSES)
const STORABLE_OPTIONS = [{ value: "si", label: "Solo almacenables" }]

function capacity(location: Location): string {
  const parts = [
    location.max_units && `${formatQuantity(location.max_units)} u.`,
    location.max_weight_kg && `${formatQuantity(location.max_weight_kg)} kg`,
    location.max_volume_m3 && `${formatQuantity(location.max_volume_m3)} m³`,
  ].filter(Boolean)
  return parts.length > 0 ? parts.join(" · ") : "Sin límite"
}

export function LocationsPage() {
  const access = useWarehouseAccess()
  const list = useListSearchParams(["deposito", "tipo", "proposito", "almacenables"] as const)
  const { update, filters } = list
  const warehouses = useWarehouseOptions()
  const type = LOCATION_TYPES.includes(filters.tipo as LocationType)
    ? (filters.tipo as LocationType)
    : undefined
  const purpose = SPECIAL_PURPOSES.includes(filters.proposito as SpecialPurpose)
    ? (filters.proposito as SpecialPurpose)
    : undefined

  const { data, error, isPending, isError, isFetching, isPlaceholderData, refetch } = useLocations({
    page: list.page,
    page_size: LOCATIONS_PAGE_SIZE,
    q: list.q || undefined,
    warehouse_id: filters.deposito || undefined,
    location_type: type,
    special_purpose: purpose,
    storable_only: filters.almacenables === "si" ? true : undefined,
    is_active: list.isActive,
  })
  const [creating, setCreating] = useState(false)
  const [editing, setEditing] = useState<Location | null>(null)
  const [confirm, setConfirm] = useState<ConfirmRequest | null>(null)

  usePageClamp(data, isPlaceholderData, list.page, (page) => update({ page }))
  const items = data?.items ?? []
  const columns = access.canManage ? 6 : 5

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Ubicaciones"
        description="Sectores, pasillos, estanterías, niveles, posiciones y ubicaciones especiales."
        actions={
          access.canManage && (
            <Button onClick={() => setCreating(true)}>
              <Plus aria-hidden="true" />
              Nueva ubicación
            </Button>
          )
        }
      />

      <Card className="gap-0 py-0">
        <CardHeader className="flex flex-col gap-3 border-b px-4 py-4 [.border-b]:pb-4">
          <div className="flex w-full flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
            <SearchInput
              label="Buscar ubicaciones"
              placeholder="Código o nombre…"
              value={list.q}
              onSearch={(q) => update({ q })}
            />
            <FilterSelect
              label="Filtrar por depósito"
              allLabel="Todos los depósitos"
              value={filters.deposito}
              options={warehouses.options}
              onChange={(deposito) => update({ filters: { deposito } })}
            />
            <FilterSelect
              label="Filtrar por tipo"
              allLabel="Todos los tipos"
              value={filters.tipo}
              options={TYPE_OPTIONS}
              onChange={(tipo) =>
                update({
                  filters: { tipo, proposito: tipo === "SPECIAL" ? filters.proposito : "" },
                })
              }
            />
            <FilterSelect
              label="Filtrar por propósito especial"
              allLabel="Todo propósito"
              value={filters.proposito}
              options={PURPOSE_OPTIONS}
              onChange={(proposito) => update({ filters: { proposito } })}
            />
            <FilterSelect
              label="Filtrar por almacenables"
              allLabel="Todas las ubicaciones"
              value={filters.almacenables}
              options={STORABLE_OPTIONS}
              onChange={(almacenables) => update({ filters: { almacenables } })}
            />
            <StatusFilter value={list.status} onChange={(status) => update({ status })} />
          </div>
          {data && (
            <p className="text-sm text-muted-foreground">
              {pluralize(data.total, "ubicación", "ubicaciones")}
            </p>
          )}
        </CardHeader>
        <CardContent className="px-0">
          {isPending && (
            <span role="status" className="sr-only">
              Cargando ubicaciones…
            </span>
          )}
          {isError ? (
            <div className="p-4">
              <QueryError
                title="No se pudieron cargar las ubicaciones."
                error={error}
                onRetry={() => void refetch()}
                retrying={isFetching}
              />
            </div>
          ) : !isPending && items.length === 0 ? (
            <EmptyState
              icon={list.hasFilters ? undefined : MapPin}
              title={
                list.hasFilters
                  ? "No hay ubicaciones que coincidan con los filtros."
                  : "Todavía no hay ubicaciones registradas."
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
              aria-label="Ubicaciones"
              aria-busy={isPending || isPlaceholderData}
              className={cn(isPlaceholderData && "opacity-60 transition-opacity")}
            >
              <TableHeader className="bg-muted/40">
                <TableRow className="hover:bg-transparent">
                  <TableHead className="px-4">Ubicación</TableHead>
                  <TableHead className="px-4">Tipo</TableHead>
                  <TableHead className="hidden px-4 md:table-cell">Cliente dedicado</TableHead>
                  <TableHead className="hidden px-4 lg:table-cell">Capacidad</TableHead>
                  <TableHead className="px-4">Estado</TableHead>
                  {access.canManage && (
                    <TableHead className="px-4">
                      <span className="sr-only">Acciones</span>
                    </TableHead>
                  )}
                </TableRow>
              </TableHeader>
              <TableBody>
                {isPending ? (
                  <TableSkeletonRows columns={columns} />
                ) : (
                  items.map((location) => (
                    <TableRow key={location.id}>
                      <TableCell className="px-4 py-3">
                        <div className="flex min-w-0 flex-col gap-0.5">
                          <span className="font-mono font-medium">{location.full_code}</span>
                          <span className="text-xs text-muted-foreground">
                            <Link
                              to={`/depositos/${location.warehouse_id}`}
                              className="hover:underline"
                            >
                              {location.warehouse_code}
                            </Link>
                            {location.name && ` · ${location.name}`}
                          </span>
                        </div>
                      </TableCell>
                      <TableCell className="px-4 py-3">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span>{LOCATION_TYPE_LABELS[location.location_type]}</span>
                          {location.special_purpose && (
                            <ToneBadge tone="neutral">
                              {SPECIAL_PURPOSE_LABELS[location.special_purpose]}
                            </ToneBadge>
                          )}
                          {location.is_storable && <ToneBadge tone="info">Almacenable</ToneBadge>}
                        </div>
                      </TableCell>
                      <TableCell className="hidden max-w-56 truncate px-4 py-3 md:table-cell">
                        {location.customer_name ?? (
                          <span className="text-muted-foreground">Compartida</span>
                        )}
                      </TableCell>
                      <TableCell className="hidden px-4 py-3 text-muted-foreground lg:table-cell">
                        {capacity(location)}
                      </TableCell>
                      <TableCell className="px-4 py-3">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <ActiveBadge active={location.is_active} />
                          <LocationBlockBadges location={location} />
                        </div>
                      </TableCell>
                      {access.canManage && (
                        <TableCell className="px-4 py-3 text-right">
                          <LocationActions
                            location={location}
                            onEdit={setEditing}
                            onConfirm={setConfirm}
                          />
                        </TableCell>
                      )}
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

      <LocationFormDialog open={creating} onOpenChange={setCreating} warehouseId={undefined} />
      <LocationFormDialog
        open={editing !== null}
        onOpenChange={(open) => !open && setEditing(null)}
        location={editing ?? undefined}
      />
      <ConfirmDialog request={confirm} onClose={() => setConfirm(null)} />
    </div>
  )
}
