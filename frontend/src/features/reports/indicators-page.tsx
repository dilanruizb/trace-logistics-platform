import { Gauge } from "lucide-react"
import { useState } from "react"

import { EmptyState, QueryError } from "@/components/data-states"
import { FilterSelect } from "@/components/filter-select"
import { PageHeader } from "@/components/page-header"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { useCustomerOptions, useCustomerScope } from "@/features/customers/use-customers"
import { DateFilter } from "@/features/movements/date-filter"
import { BarChart, RingGauge, type BarDatum } from "@/features/reports/charts"
import { formatNumber } from "@/features/reports/report-labels"
import { useIndicators } from "@/features/reports/use-reports"
import { formatDate } from "@/lib/format"
import type { Indicator } from "@/types/reports"

const NO_DATA = "Sin datos suficientes"

function unitLabel(unit: string): string {
  if (unit === "hours" || unit === "horas") return "h"
  if (unit === "percent" || unit === "porcentaje") return "%"
  return unit
}

function isPercent(indicator: Indicator): boolean {
  return unitLabel(indicator.unit) === "%"
}

function breakdownData(indicator: Indicator): BarDatum[] {
  const raw = indicator.breakdown
  if (!raw) return []
  const entries = Array.isArray(raw)
    ? raw.map((entry) => ({ label: entry.label ?? entry.type ?? "—", value: entry.count }))
    : Object.entries(raw).map(([label, value]) => ({ label, value }))
  return entries.map((entry, index) => ({ key: `${index}-${entry.label}`, ...entry }))
}

function IndicatorCard({ indicator }: { indicator: Indicator }) {
  const usable = indicator.available && indicator.value !== null
  const unit = unitLabel(indicator.unit)
  const bars = usable ? breakdownData(indicator) : []
  return (
    <Card data-testid={`indicator-card-${indicator.code}`} className="h-full">
      <CardHeader>
        <CardTitle className="text-sm font-medium text-muted-foreground">
          {indicator.name}
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <div className="flex items-center gap-4">
          {usable && isPercent(indicator) && (
            <RingGauge value={indicator.value ?? 0} label={indicator.name} />
          )}
          {usable ? (
            <p className="text-3xl font-semibold tabular-nums">
              {formatNumber(indicator.value)}
              <span className="ml-1 text-base font-normal text-muted-foreground">{unit}</span>
            </p>
          ) : (
            <p className="text-base font-medium text-muted-foreground" role="status">
              {NO_DATA}
            </p>
          )}
        </div>
        {bars.length > 0 && <BarChart title="Desglose por tipo" data={bars} />}
        {!usable && indicator.note && (
          <p className="text-sm text-muted-foreground">{indicator.note}</p>
        )}
        <details className="text-sm">
          <summary className="cursor-pointer rounded-sm font-medium focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none">
            Detalle del cálculo
          </summary>
          <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
            <dt className="text-muted-foreground">Fórmula</dt>
            <dd>{indicator.formula}</dd>
            {indicator.basis && (
              <>
                <dt className="text-muted-foreground">Base</dt>
                <dd>{indicator.basis}</dd>
              </>
            )}
            {indicator.numerator !== null && (
              <>
                <dt className="text-muted-foreground">Numerador</dt>
                <dd className="tabular-nums">{formatNumber(indicator.numerator)}</dd>
              </>
            )}
            {indicator.denominator !== null && (
              <>
                <dt className="text-muted-foreground">Denominador</dt>
                <dd className="tabular-nums">{formatNumber(indicator.denominator)}</dd>
              </>
            )}
            {indicator.sample_size !== null && (
              <>
                <dt className="text-muted-foreground">Muestra</dt>
                <dd className="tabular-nums">{formatNumber(indicator.sample_size, 0)}</dd>
              </>
            )}
            <dt className="text-muted-foreground">Período</dt>
            <dd>
              {formatDate(indicator.period?.date_from, "inicio")} –{" "}
              {formatDate(indicator.period?.date_to, "hoy")}
            </dd>
            {indicator.note && (
              <>
                <dt className="text-muted-foreground">Nota</dt>
                <dd>{indicator.note}</dd>
              </>
            )}
          </dl>
        </details>
      </CardContent>
    </Card>
  )
}

export function IndicatorsPage() {
  const scope = useCustomerScope()
  const customers = useCustomerOptions({ enabled: scope.canChooseCustomer })
  const [dateFrom, setDateFrom] = useState("")
  const [dateTo, setDateTo] = useState("")
  const [customerId, setCustomerId] = useState("")

  const { data, error, isPending, isError, isFetching, refetch } = useIndicators({
    date_from: dateFrom || undefined,
    date_to: dateTo || undefined,
    customer_id: scope.canChooseCustomer ? customerId || undefined : undefined,
  })

  const timeBars: BarDatum[] = (data ?? [])
    .filter(
      (indicator) =>
        indicator.available && indicator.value !== null && unitLabel(indicator.unit) === "h"
    )
    .map((indicator) => ({
      key: indicator.code,
      label: indicator.name,
      value: indicator.value ?? 0,
    }))

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Indicadores"
        description="Indicadores operativos calculados sobre datos reales. Cada tarjeta detalla su fórmula y base."
      />
      <form
        aria-label="Filtros de indicadores"
        onSubmit={(event) => event.preventDefault()}
        className="flex flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center"
      >
        <DateFilter label="Desde" value={dateFrom} onChange={setDateFrom} />
        <DateFilter label="Hasta" value={dateTo} onChange={setDateTo} />
        {scope.canChooseCustomer && (
          <FilterSelect
            label="Filtrar por cliente"
            allLabel="Todos los clientes"
            value={customerId}
            options={customers.options}
            onChange={setCustomerId}
          />
        )}
      </form>
      {isPending && (
        <div
          role="status"
          aria-label="Cargando indicadores"
          className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4"
        >
          {Array.from({ length: 8 }, (_, index) => (
            <Skeleton key={index} className="h-40" />
          ))}
        </div>
      )}
      {isError && (
        <QueryError
          title="No se pudieron cargar los indicadores."
          error={error}
          onRetry={() => void refetch()}
          retrying={isFetching}
        />
      )}
      {data && data.length === 0 && (
        <Card>
          <EmptyState icon={Gauge} title="No hay indicadores disponibles" />
        </Card>
      )}
      {data && data.length > 0 && (
        <>
          <div
            data-testid="indicators-grid"
            className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4 [&>*]:min-w-0"
          >
            {data.map((indicator) => (
              <IndicatorCard key={indicator.code} indicator={indicator} />
            ))}
          </div>
          {timeBars.length > 0 && (
            <Card>
              <CardContent>
                <BarChart
                  testId="indicators-times-chart"
                  title="Tiempos promedio por etapa (horas)"
                  data={timeBars}
                  unit="h"
                />
              </CardContent>
            </Card>
          )}
        </>
      )}
    </div>
  )
}
