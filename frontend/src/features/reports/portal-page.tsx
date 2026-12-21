import { Download, FileText } from "lucide-react"
import { useState } from "react"

import { EmptyState, QueryError } from "@/components/data-states"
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
import { useCustomerOptions, useCustomerScope } from "@/features/customers/use-customers"
import { formatBytes } from "@/features/receipts/evidence-file"
import { humanizeKey, PORTAL_KIND_LABELS, PORTAL_KINDS } from "@/features/reports/report-labels"
import {
  useDownloadPortalDocument,
  usePortalDocuments,
  usePortalOverview,
} from "@/features/reports/use-reports"
import { describeApiError } from "@/lib/api-errors"
import { formatDateTime } from "@/lib/format"
import type { PortalDocumentKind } from "@/types/reports"

const PAGE_SIZE = 20

function Metric({ label, value, testId }: { label: string; value: number; testId: string }) {
  return (
    <div data-testid={testId} className="flex flex-col gap-0.5 rounded-lg border p-4">
      <dt className="text-sm text-muted-foreground">{label}</dt>
      <dd className="text-2xl font-semibold tabular-nums">{value.toLocaleString("es-AR")}</dd>
    </div>
  )
}

export function PortalPage() {
  const scope = useCustomerScope()
  const customers = useCustomerOptions({ enabled: scope.canChooseCustomer })
  const [customerId, setCustomerId] = useState("")
  const [kind, setKind] = useState("")
  const [page, setPage] = useState(1)
  // Un usuario interno debe indicar el cliente; el externo queda acotado por el backend.
  const needsCustomer = !scope.isExternal
  const ready = !needsCustomer || customerId !== ""
  const effectiveCustomer = scope.isExternal ? "" : customerId

  const overview = usePortalOverview(effectiveCustomer, ready)
  const documents = usePortalDocuments(
    {
      page,
      page_size: PAGE_SIZE,
      customer_id: effectiveCustomer || undefined,
      kind: (kind || undefined) as PortalDocumentKind | undefined,
    },
    ready
  )
  const download = useDownloadPortalDocument(effectiveCustomer || undefined)
  const data = overview.data
  const docs = documents.data

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Portal de clientes"
        description="Resumen de tu operación y documentos descargables."
      />
      {needsCustomer && (
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
          <FilterSelect
            label="Cliente del portal"
            allLabel="Seleccioná un cliente"
            value={customerId}
            options={customers.options}
            onChange={(value) => {
              setCustomerId(value)
              setPage(1)
            }}
          />
        </div>
      )}
      {!ready ? (
        <Card>
          <EmptyState
            title="Elegí un cliente"
            description="El portal muestra la información de un cliente por vez."
          />
        </Card>
      ) : (
        <>
          <section aria-labelledby="portal-overview-title" className="flex flex-col gap-3">
            <h2 id="portal-overview-title" className="text-lg font-semibold">
              Resumen
            </h2>
            {overview.isPending && (
              <div
                role="status"
                aria-label="Cargando resumen"
                className="grid grid-cols-2 gap-3 lg:grid-cols-4"
              >
                {Array.from({ length: 8 }, (_, index) => (
                  <Skeleton key={index} className="h-20" />
                ))}
              </div>
            )}
            {overview.isError && (
              <QueryError
                title="No se pudo cargar el resumen."
                error={overview.error}
                onRetry={() => void overview.refetch()}
                retrying={overview.isFetching}
              />
            )}
            {data && (
              <div data-testid="portal-overview" className="flex flex-col gap-4">
                <dl className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                  <Metric
                    testId="portal-stock-on-hand"
                    label="Existencia física"
                    value={data.stock.on_hand}
                  />
                  <Metric
                    testId="portal-stock-available"
                    label="Disponible"
                    value={data.stock.available}
                  />
                  <Metric
                    testId="portal-stock-reserved"
                    label="Reservado"
                    value={data.stock.reserved}
                  />
                  <Metric
                    testId="portal-stock-blocked"
                    label="Bloqueado"
                    value={data.stock.blocked}
                  />
                  <Metric
                    testId="portal-stock-inspection"
                    label="En inspección"
                    value={data.stock.inspection}
                  />
                  <Metric
                    testId="portal-open-orders"
                    label="Pedidos abiertos"
                    value={data.open_orders}
                  />
                  <Metric
                    testId="portal-in-transit"
                    label="Envíos en tránsito"
                    value={data.shipments_in_transit}
                  />
                  <Metric
                    testId="portal-open-incidents"
                    label="Incidencias abiertas"
                    value={data.open_incidents}
                  />
                </dl>
                <Card>
                  <CardHeader>
                    <CardTitle className="text-base">Últimas entregas</CardTitle>
                  </CardHeader>
                  <CardContent>
                    {data.recent_deliveries.length === 0 ? (
                      <p className="text-sm text-muted-foreground">
                        Todavía no hay entregas registradas.
                      </p>
                    ) : (
                      <ul className="flex flex-col gap-2 text-sm">
                        {data.recent_deliveries.map((delivery, index) => (
                          <li key={index} className="flex flex-wrap gap-x-4 gap-y-1">
                            {Object.entries(delivery)
                              .filter(([, value]) => value !== null && value !== "")
                              .map(([key, value]) => (
                                <span key={key}>
                                  <span className="text-muted-foreground">
                                    {humanizeKey(key)}:{" "}
                                  </span>
                                  {String(value)}
                                </span>
                              ))}
                          </li>
                        ))}
                      </ul>
                    )}
                  </CardContent>
                </Card>
                <p className="text-xs text-muted-foreground">
                  Actualizado el {formatDateTime(data.generated_at)}
                </p>
              </div>
            )}
          </section>
          <section aria-labelledby="portal-documents-title" className="flex flex-col gap-3">
            <h2 id="portal-documents-title" className="text-lg font-semibold">
              Documentos
            </h2>
            <FilterSelect
              label="Filtrar por tipo de documento"
              allLabel="Todos los tipos"
              value={kind}
              options={PORTAL_KINDS.map((value) => ({
                value,
                label: PORTAL_KIND_LABELS[value],
              }))}
              onChange={(value) => {
                setKind(value)
                setPage(1)
              }}
              className="sm:w-60"
            />
            {download.isError && (
              <div
                role="alert"
                className="rounded-md border border-destructive/30 p-3 text-sm text-destructive"
              >
                No se pudo descargar el documento. {describeApiError(download.error)}
              </div>
            )}
            <Card className="gap-0 py-0">
              <CardContent className="p-0">
                {documents.isError ? (
                  <QueryError
                    className="m-4"
                    title="No se pudieron cargar los documentos."
                    error={documents.error}
                    onRetry={() => void documents.refetch()}
                    retrying={documents.isFetching}
                  />
                ) : documents.isPending ? (
                  <div
                    role="status"
                    aria-label="Cargando documentos"
                    className="flex flex-col gap-2 p-4"
                  >
                    <Skeleton className="h-8" />
                    <Skeleton className="h-8" />
                    <Skeleton className="h-8" />
                  </div>
                ) : docs && docs.items.length === 0 ? (
                  <EmptyState
                    icon={FileText}
                    title="No hay documentos"
                    description="No se encontraron documentos descargables."
                  />
                ) : (
                  <Table data-testid="portal-documents-table">
                    <caption className="sr-only">Documentos descargables</caption>
                    <TableHeader>
                      <TableRow>
                        <TableHead className="px-4">Archivo</TableHead>
                        <TableHead className="px-4">Tipo</TableHead>
                        <TableHead className="px-4">Referencia</TableHead>
                        <TableHead className="px-4">Tamaño</TableHead>
                        <TableHead className="px-4">Fecha</TableHead>
                        <TableHead className="px-4 text-right">Descarga</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {docs?.items.map((document) => (
                        <TableRow key={`${document.kind}-${document.id}`}>
                          <TableCell className="px-4 py-3 font-medium">
                            {document.file_name}
                          </TableCell>
                          <TableCell className="px-4 py-3">
                            {PORTAL_KIND_LABELS[document.kind] ?? document.kind}
                          </TableCell>
                          <TableCell className="px-4 py-3">{document.reference ?? "—"}</TableCell>
                          <TableCell className="px-4 py-3">
                            {document.size_bytes === null ? "—" : formatBytes(document.size_bytes)}
                          </TableCell>
                          <TableCell className="px-4 py-3">
                            {formatDateTime(document.created_at)}
                          </TableCell>
                          <TableCell className="px-4 py-3 text-right">
                            <Button
                              variant="outline"
                              size="sm"
                              data-testid={`portal-download-${document.id}`}
                              aria-label={`Descargar ${document.file_name}`}
                              disabled={download.isPending}
                              onClick={() => download.mutate(document)}
                            >
                              <Download aria-hidden="true" />
                              Descargar
                            </Button>
                          </TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                )}
              </CardContent>
              {docs && docs.total > 0 && (
                <CardFooter className="border-t px-4 py-3">
                  <PaginationBar
                    page={page}
                    pages={docs.pages}
                    pageSize={PAGE_SIZE}
                    total={docs.total}
                    onPageChange={setPage}
                    disabled={documents.isFetching}
                  />
                </CardFooter>
              )}
            </Card>
          </section>
        </>
      )}
    </div>
  )
}
