import { ArrowLeft, Download, FileSpreadsheet, Info } from "lucide-react"
import { Link, useParams } from "react-router"

import { EmptyState, QueryError, TableSkeletonRows } from "@/components/data-states"
import { FilterSelect } from "@/components/filter-select"
import { PageHeader } from "@/components/page-header"
import { PaginationBar } from "@/components/pagination-bar"
import { SearchInput } from "@/components/search-input"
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
import { useCarrierOptions } from "@/features/carriers/use-carriers"
import { useAuth } from "@/features/auth/auth-context"
import { useCustomerOptions, useCustomerScope } from "@/features/customers/use-customers"
import { DateFilter } from "@/features/movements/date-filter"
import { useProducts } from "@/features/products/use-products"
import { formatCell, humanizeKey, isNumericColumn } from "@/features/reports/report-labels"
import {
  useExportReport,
  useReport,
  useReportCatalog,
  useReportsAccess,
} from "@/features/reports/use-reports"
import { useWarehouseOptions } from "@/features/warehouses/use-warehouses"
import { useListSearchParams } from "@/hooks/use-list-params"
import { usePageClamp } from "@/hooks/use-page-clamp"
import { describeApiError } from "@/lib/api-errors"
import { formatDateTime } from "@/lib/format"
import { cn } from "@/lib/utils"
import type { ExportFormat, ReportFilters } from "@/types/reports"

export const REPORT_PAGE_SIZE = 25

export function ReportViewerPage() {
  const { code = "" } = useParams()
  const access = useReportsAccess()
  const scope = useCustomerScope()
  const { hasPermission } = useAuth()
  const catalog = useReportCatalog()
  const item = catalog.data?.find((report) => report.code === code)
  const applicable = new Set(item?.filters ?? [])

  const canWarehouses = !access.isExternal && hasPermission("warehouses.read")
  const canCarriers = !access.isExternal && hasPermission("carriers.read")
  const canProducts = hasPermission("products.read")
  const customers = useCustomerOptions({ enabled: scope.canChooseCustomer })
  const warehouses = useWarehouseOptions({ enabled: canWarehouses })
  const carriers = useCarrierOptions({ enabled: canCarriers })
  const products = useProducts({ page: 1, page_size: 100 }, { enabled: canProducts })
  const productOptions = (products.data?.items ?? []).map((product) => ({
    value: product.id,
    label: `${product.sku} — ${product.name}`,
  }))

  const list = useListSearchParams([
    "desde",
    "hasta",
    "cliente",
    "deposito",
    "producto",
    "situacion",
    "transportista",
    "operacion",
  ] as const)
  const { update, filters } = list

  const reportFilters: ReportFilters = {
    date_from: filters.desde || undefined,
    date_to: filters.hasta || undefined,
    // Los filtros solo se envían si el reporte los admite (y el de cliente solo a internos).
    customer_id: scope.canChooseCustomer ? filters.cliente || undefined : undefined,
    warehouse_id: filters.deposito || undefined,
    product_id: filters.producto || undefined,
    status: filters.situacion || undefined,
    carrier_id: filters.transportista || undefined,
    operation_type: filters.operacion || undefined,
  }
  const invalidRange = Boolean(filters.desde && filters.hasta && filters.desde > filters.hasta)

  const { data, error, isPending, isError, isFetching, isPlaceholderData, refetch } = useReport(
    code,
    { page: list.page, page_size: REPORT_PAGE_SIZE, ...reportFilters }
  )
  usePageClamp(
    data ? { pages: Math.ceil(data.total / data.page_size) } : undefined,
    isPlaceholderData,
    list.page,
    (page) => update({ page })
  )
  const exporter = useExportReport(code)
  const columns = data?.columns ?? item?.columns ?? []
  const rows = data?.rows ?? []
  const title = data?.name ?? item?.name ?? "Reporte"
  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1
  const show = (key: string) => applicable.has(key)

  const exportAs = (format: ExportFormat) => exporter.mutate({ format, filters: reportFilters })

  return (
    <div className="flex flex-col gap-6">
      <Button asChild variant="ghost" size="sm" className="self-start">
        <Link to="/reportes">
          <ArrowLeft aria-hidden="true" />
          Reportes
        </Link>
      </Button>
      <PageHeader
        title={title}
        description={item?.description}
        actions={
          access.canExport && (
            <>
              <Button
                variant="outline"
                data-testid="report-export-csv"
                disabled={exporter.isPending || isPending || isError}
                onClick={() => exportAs("csv")}
              >
                <Download aria-hidden="true" />
                Exportar CSV
              </Button>
              <Button
                variant="outline"
                data-testid="report-export-xlsx"
                disabled={exporter.isPending || isPending || isError}
                onClick={() => exportAs("xlsx")}
              >
                <FileSpreadsheet aria-hidden="true" />
                Exportar XLSX
              </Button>
            </>
          )
        }
      />
      {exporter.isError && (
        <div
          role="alert"
          className="rounded-md border border-destructive/30 p-3 text-sm text-destructive"
        >
          No se pudo exportar el reporte. {describeApiError(exporter.error)}
        </div>
      )}
      <Card className="gap-0 py-0">
        <CardHeader className="flex flex-col gap-3 border-b px-4 py-4 [.border-b]:pb-4">
          <form
            aria-label="Filtros del reporte"
            onSubmit={(event) => event.preventDefault()}
            className="flex w-full flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center"
          >
            {show("date_from") && (
              <DateFilter
                label="Desde"
                value={filters.desde}
                onChange={(desde) => update({ filters: { desde } })}
              />
            )}
            {show("date_to") && (
              <DateFilter
                label="Hasta"
                value={filters.hasta}
                onChange={(hasta) => update({ filters: { hasta } })}
              />
            )}
            {show("customer_id") && scope.canChooseCustomer && (
              <FilterSelect
                label="Filtrar por cliente"
                allLabel="Todos los clientes"
                value={filters.cliente}
                options={customers.options}
                onChange={(cliente) => update({ filters: { cliente } })}
              />
            )}
            {show("warehouse_id") && canWarehouses && (
              <FilterSelect
                label="Filtrar por depósito"
                allLabel="Todos los depósitos"
                value={filters.deposito}
                options={warehouses.options}
                onChange={(deposito) => update({ filters: { deposito } })}
              />
            )}
            {show("product_id") && canProducts && (
              <FilterSelect
                label="Filtrar por producto"
                allLabel="Todos los productos"
                value={filters.producto}
                options={productOptions}
                onChange={(producto) => update({ filters: { producto } })}
                className="sm:w-56"
              />
            )}
            {show("carrier_id") && canCarriers && (
              <FilterSelect
                label="Filtrar por transportista"
                allLabel="Todos los transportistas"
                value={filters.transportista}
                options={carriers.options}
                onChange={(transportista) => update({ filters: { transportista } })}
              />
            )}
            {show("status") && (
              <SearchInput
                label="Filtrar por estado"
                placeholder="Estado (p. ej. COMPLETED)…"
                value={filters.situacion}
                onSearch={(situacion) => update({ filters: { situacion } })}
                className="sm:max-w-52"
              />
            )}
            {show("operation_type") && (
              <SearchInput
                label="Filtrar por tipo de operación"
                placeholder="Tipo de operación…"
                value={filters.operacion}
                onSearch={(operacion) => update({ filters: { operacion } })}
                className="sm:max-w-52"
              />
            )}
            {(filters.desde ||
              filters.hasta ||
              filters.cliente ||
              filters.deposito ||
              filters.producto ||
              filters.situacion ||
              filters.transportista ||
              filters.operacion) && (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() =>
                  update({
                    filters: {
                      desde: "",
                      hasta: "",
                      cliente: "",
                      deposito: "",
                      producto: "",
                      situacion: "",
                      transportista: "",
                      operacion: "",
                    },
                  })
                }
              >
                Limpiar filtros
              </Button>
            )}
          </form>
          {invalidRange && (
            <p role="alert" className="text-sm text-destructive">
              La fecha «Desde» no puede ser posterior a «Hasta».
            </p>
          )}
          {data && data.filters_ignored.length > 0 && (
            <p className="flex items-start gap-2 text-xs text-muted-foreground">
              <Info className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
              Filtros no aplicables a este reporte (ignorados):{" "}
              {data.filters_ignored.map(humanizeKey).join(", ")}.
            </p>
          )}
        </CardHeader>
        {data && Object.keys(data.summary ?? {}).length > 0 && (
          <CardContent className="border-b px-4 py-4">
            <dl
              aria-label="Resumen del reporte"
              data-testid="report-summary"
              className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-4"
            >
              {Object.entries(data.summary).map(([key, value]) => (
                <div key={key} className="flex flex-col gap-0.5">
                  <dt className="text-xs text-muted-foreground">{humanizeKey(key)}</dt>
                  <dd className="text-lg font-semibold tabular-nums">
                    {value !== null && typeof value === "object" ? (
                      <ul className="text-sm font-normal">
                        {Object.entries(value).map(([k, v]) => (
                          <li key={k}>
                            {k}: {typeof v === "number" ? v.toLocaleString("es-AR") : String(v)}
                          </li>
                        ))}
                      </ul>
                    ) : typeof value === "number" ? (
                      value.toLocaleString("es-AR", { maximumFractionDigits: 3 })
                    ) : (
                      (value ?? "—")
                    )}
                  </dd>
                </div>
              ))}
            </dl>
          </CardContent>
        )}
        <CardContent className="p-0">
          {isError ? (
            <QueryError
              className="m-4"
              title="No se pudo cargar el reporte."
              error={error}
              onRetry={() => void refetch()}
              retrying={isFetching}
            />
          ) : !isPending && rows.length === 0 ? (
            <EmptyState
              title="Sin resultados"
              description="No hay datos para los filtros seleccionados."
            />
          ) : (
            <Table data-testid="reports-table" aria-busy={isPending || isFetching}>
              <caption className="sr-only">{title}</caption>
              <TableHeader>
                <TableRow>
                  {columns.map((column) => (
                    <TableHead
                      key={column.key}
                      scope="col"
                      className={cn("px-4", isNumericColumn(column) && "text-right")}
                    >
                      {column.label}
                    </TableHead>
                  ))}
                </TableRow>
              </TableHeader>
              <TableBody className={cn(isPlaceholderData && "opacity-60")}>
                {isPending ? (
                  <TableSkeletonRows columns={Math.max(columns.length, 4)} />
                ) : (
                  rows.map((row, index) => (
                    <TableRow key={index}>
                      {columns.map((column) => (
                        <TableCell
                          key={column.key}
                          className={cn(
                            "px-4 py-3",
                            isNumericColumn(column) && "text-right tabular-nums"
                          )}
                        >
                          {formatCell(column, row)}
                        </TableCell>
                      ))}
                    </TableRow>
                  ))
                )}
              </TableBody>
            </Table>
          )}
        </CardContent>
        {data && data.total > 0 && (
          <CardFooter className="flex-col items-stretch gap-2 border-t px-4 py-3">
            <PaginationBar
              page={list.page}
              pages={pages}
              pageSize={REPORT_PAGE_SIZE}
              total={data.total}
              onPageChange={(page) => update({ page })}
              disabled={isFetching}
            />
            <p className="text-xs text-muted-foreground">
              Generado el {formatDateTime(data.generated_at)}
            </p>
          </CardFooter>
        )}
      </Card>
    </div>
  )
}
