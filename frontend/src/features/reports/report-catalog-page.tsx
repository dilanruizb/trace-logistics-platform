import { ChartColumn } from "lucide-react"
import { Link } from "react-router"

import { EmptyState, QueryError } from "@/components/data-states"
import { PageHeader } from "@/components/page-header"
import { Badge } from "@/components/ui/badge"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { useReportCatalog } from "@/features/reports/use-reports"

export function ReportCatalogPage() {
  const { data, isPending, isError, error, refetch, isFetching } = useReportCatalog()

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Reportes"
        description="Consultá y exportá la información operativa. Cada reporte respeta el alcance de tu usuario."
      />
      {isPending && (
        <div
          aria-label="Cargando reportes"
          className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3"
          role="status"
        >
          {Array.from({ length: 6 }, (_, index) => (
            <Skeleton key={index} className="h-32" />
          ))}
        </div>
      )}
      {isError && (
        <QueryError
          title="No se pudo cargar el catálogo de reportes."
          error={error}
          onRetry={() => void refetch()}
          retrying={isFetching}
        />
      )}
      {data && data.length === 0 && (
        <Card>
          <EmptyState
            icon={ChartColumn}
            title="No hay reportes disponibles"
            description="Tu usuario no tiene reportes habilitados."
          />
        </Card>
      )}
      {data && data.length > 0 && (
        <ul
          aria-label="Catálogo de reportes"
          data-testid="reports-catalog"
          className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3"
        >
          {data.map((report) => (
            <li key={report.code}>
              <Link
                to={`/reportes/${encodeURIComponent(report.code)}`}
                data-testid={`report-card-${report.code}`}
                className="block h-full rounded-xl focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
              >
                <Card className="h-full transition-colors hover:bg-muted/40">
                  <CardHeader>
                    <CardTitle className="flex items-center justify-between gap-2 text-base">
                      <span>{report.name}</span>
                      {report.audience === "internal" && <Badge variant="outline">Interno</Badge>}
                    </CardTitle>
                  </CardHeader>
                  <CardContent className="text-sm text-muted-foreground">
                    {report.description}
                  </CardContent>
                </Card>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
