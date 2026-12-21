import { ArrowLeft } from "lucide-react"
import { Link, useParams } from "react-router"

import { QueryError } from "@/components/data-states"
import { DetailList } from "@/components/detail-list"
import { FilterSelect } from "@/components/filter-select"
import { PageHeader } from "@/components/page-header"
import { PaginationBar } from "@/components/pagination-bar"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { DateFilter } from "@/features/movements/date-filter"
import { TraceEventList } from "@/features/traceability/trace-event-list"
import { useTrajectory } from "@/features/traceability/use-traceability"
import { useListSearchParams } from "@/hooks/use-list-params"
import { usePageClamp } from "@/hooks/use-page-clamp"
import { SUBJECT_LABELS, TRAJECTORY_KIND_LABELS } from "@/lib/audit-labels"
import { optionsFrom } from "@/lib/catalog-labels"
import { pluralize } from "@/lib/format"
import { formatQuantity } from "@/lib/quantity"
import type { TrajectorySubject, TrajectorySummary } from "@/types/audit"

export const TRAJECTORY_PAGE_SIZE = 25
const KIND_OPTIONS = optionsFrom(TRAJECTORY_KIND_LABELS, Object.keys(TRAJECTORY_KIND_LABELS))

const BACK_ROUTES: Record<TrajectorySubject, string> = {
  product: "/productos",
  lot: "/lotes",
  serial: "/series",
}

function SummaryCard({
  summary,
  subject,
}: {
  summary: TrajectorySummary
  subject: TrajectorySubject
}) {
  const stock = summary.stock_by_location ?? []
  return (
    <Card className="gap-4">
      <CardHeader>
        <CardTitle className="text-base">Resumen actual</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <DetailList
          items={[
            { label: SUBJECT_LABELS[subject], value: summary.label },
            { label: "SKU", value: summary.sku },
            { label: "Estado", value: summary.status },
            { label: "Propietario", value: summary.owner?.name },
          ]}
        />
        {stock.length > 0 && (
          <Table aria-label="Existencia por ubicación">
            <TableHeader className="bg-muted/40">
              <TableRow className="hover:bg-transparent">
                <TableHead className="px-4">Depósito</TableHead>
                <TableHead className="px-4">Ubicación</TableHead>
                <TableHead className="px-4 text-right">Cantidad</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {stock.map((row) => (
                <TableRow key={`${row.warehouse_code}-${row.location_code}`}>
                  <TableCell className="px-4 py-2 font-mono text-xs">
                    {row.warehouse_code}
                  </TableCell>
                  <TableCell className="px-4 py-2 font-mono text-xs">{row.location_code}</TableCell>
                  <TableCell className="px-4 py-2 text-right tabular-nums">
                    {formatQuantity(row.quantity)}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </CardContent>
    </Card>
  )
}

/** Trayectoria de un producto, lote o número de serie (`/trazabilidad/{productos|lotes|series}/:id`). */
export function TrajectoryPage({ subject }: { subject: TrajectorySubject }) {
  const { id } = useParams()
  const list = useListSearchParams(["tipo", "desde", "hasta"] as const)
  const { update, filters } = list
  const { data, error, isPending, isError, isFetching, isPlaceholderData, refetch } = useTrajectory(
    subject,
    id,
    {
      page: list.page,
      page_size: TRAJECTORY_PAGE_SIZE,
      kind: filters.tipo || undefined,
      date_from: filters.desde || undefined,
      date_to: filters.hasta || undefined,
    }
  )
  usePageClamp(data, isPlaceholderData, list.page, (page) => update({ page }))

  const label = SUBJECT_LABELS[subject]
  return (
    <div className="flex flex-col gap-6">
      <Button variant="ghost" size="sm" asChild className="w-fit">
        <Link
          to={
            subject === "product" && id
              ? `/productos/${encodeURIComponent(id)}`
              : BACK_ROUTES[subject]
          }
        >
          <ArrowLeft aria-hidden="true" />
          Volver
        </Link>
      </Button>
      <PageHeader
        title={`Trayectoria: ${label.toLowerCase()}`}
        description="Recepciones, ubicaciones, movimientos, reservas, preparación, despachos, entregas e incidencias."
      />
      {isError ? (
        <QueryError
          title="No se pudo cargar la trayectoria."
          error={error}
          onRetry={() => void refetch()}
          retrying={isFetching}
        />
      ) : isPending ? (
        <Skeleton className="h-40 w-full" aria-label="Cargando trayectoria" />
      ) : (
        <>
          {data.summary && <SummaryCard summary={data.summary} subject={subject} />}
          <Card className="gap-0 py-0">
            <CardHeader className="flex flex-col gap-3 border-b px-4 py-4 [.border-b]:pb-4">
              <div className="flex w-full flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
                <FilterSelect
                  label="Filtrar por tipo de evento"
                  allLabel="Todos los eventos"
                  value={filters.tipo}
                  options={KIND_OPTIONS}
                  onChange={(tipo) => update({ filters: { tipo } })}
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
              <p className="text-sm text-muted-foreground">
                {pluralize(data.total, "evento", "eventos")}
              </p>
            </CardHeader>
            <CardContent className="px-4 py-4">
              <TraceEventList
                events={data.items}
                label="Trayectoria"
                emptyTitle={
                  list.hasFilters
                    ? "No hay eventos que coincidan con los filtros."
                    : "Todavía no hay eventos registrados."
                }
              />
            </CardContent>
            {data.total > 0 && (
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
        </>
      )}
    </div>
  )
}

export const ProductTrajectoryPage = () => <TrajectoryPage subject="product" />
export const LotTrajectoryPage = () => <TrajectoryPage subject="lot" />
export const SerialTrajectoryPage = () => <TrajectoryPage subject="serial" />
