import { Search } from "lucide-react"
import { Link } from "react-router"

import { EmptyState, QueryError } from "@/components/data-states"
import { PageHeader } from "@/components/page-header"
import { SearchInput } from "@/components/search-input"
import { Card, CardContent } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { MIN_SEARCH_LENGTH, useTraceSearch } from "@/features/traceability/use-traceability"
import { useListSearchParams } from "@/hooks/use-list-params"
import { REF_TYPE_LABELS, traceTarget } from "@/lib/audit-labels"
import { useCustomerScope } from "@/features/customers/use-customers"

export function TraceabilityPage() {
  const scope = useCustomerScope()
  const list = useListSearchParams()
  const search = useTraceSearch(list.q)
  const term = list.q.trim()
  const results = search.data ?? []

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Trazabilidad"
        description="Buscá un producto (SKU o código), lote, serie o documento (PED-, ENV-, REC-, INC-…) para ver su recorrido."
      />
      <Card>
        <CardContent className="flex flex-col gap-4">
          <SearchInput
            label="Buscar en trazabilidad"
            placeholder="SKU, código de barras, lote, serie o número de documento…"
            value={list.q}
            onSearch={(q) => list.update({ q })}
            className="sm:max-w-xl"
          />
          {term.length < MIN_SEARCH_LENGTH ? (
            <EmptyState
              icon={Search}
              title="Ingresá al menos 2 caracteres para buscar."
              description="Los resultados se limitan a lo que tu usuario puede consultar."
            />
          ) : search.isPending ? (
            <Skeleton className="h-24 w-full" aria-label="Buscando" />
          ) : search.isError ? (
            <QueryError
              title="No se pudo realizar la búsqueda."
              error={search.error}
              onRetry={() => void search.refetch()}
              retrying={search.isFetching}
            />
          ) : results.length === 0 ? (
            <EmptyState title={`No se encontró nada para «${term}».`} />
          ) : (
            <ul className="flex flex-col divide-y rounded-md border" aria-label="Resultados">
              {results.map((result) => {
                const target = traceTarget(result, scope.isExternal)
                return (
                  <li
                    key={`${result.type}-${result.id}`}
                    className="flex flex-wrap items-center justify-between gap-2 px-4 py-3"
                  >
                    <div className="flex min-w-0 flex-col gap-0.5">
                      <span className="text-xs text-muted-foreground">
                        {REF_TYPE_LABELS[result.type.toUpperCase()] ?? result.type}
                      </span>
                      {target ? (
                        <Link to={target} className="truncate font-medium hover:underline">
                          {result.label}
                        </Link>
                      ) : (
                        <span className="truncate font-medium">{result.label}</span>
                      )}
                      {result.description && (
                        <span className="truncate text-sm text-muted-foreground">
                          {result.description}
                        </span>
                      )}
                    </div>
                  </li>
                )
              })}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  )
}
