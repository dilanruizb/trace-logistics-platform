import { Pencil, Play, Plus, Power, RotateCcw } from "lucide-react"
import { useState } from "react"

import { ActiveBadge } from "@/components/active-badge"
import { ConfirmDialog, type ConfirmRequest } from "@/components/confirm-dialog"
import { EmptyState, QueryError, TableSkeletonRows } from "@/components/data-states"
import { FilterSelect } from "@/components/filter-select"
import { PageHeader } from "@/components/page-header"
import { PaginationBar } from "@/components/pagination-bar"
import { ToneBadge, type BadgeTone } from "@/components/status-badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { useCustomerOptions } from "@/features/customers/use-customers"
import { EndpointDialog } from "@/features/integrations/endpoint-dialog"
import {
  useIntegrationDeliveries,
  useIntegrationEndpoints,
  useIntegrationStatus,
  useRetryIntegrationDelivery,
  useSaveIntegrationEndpoint,
  useTestIntegrationEndpoint,
} from "@/features/integrations/use-integrations"
import { describeApiError } from "@/lib/api-errors"
import { formatDateTime } from "@/lib/format"
import { DELIVERY_STATUS_LABELS, eventLabel } from "@/lib/notification-labels"
import {
  DELIVERY_STATUSES,
  type DeliveryStatus,
  type IntegrationEndpoint,
  type IntegrationTestResult,
} from "@/types/notifications"

const STATUS_TONES: Record<DeliveryStatus, BadgeTone> = {
  PENDING: "info",
  SENT: "success",
  FAILED: "danger",
  SKIPPED: "neutral",
}

const STATUS_OPTIONS = DELIVERY_STATUSES.map((value) => ({
  value,
  label: DELIVERY_STATUS_LABELS[value],
}))

function StatusCard() {
  const status = useIntegrationStatus()
  return (
    <Card data-testid="integration-status">
      <CardHeader>
        <CardTitle className="text-base">Estado de los canales</CardTitle>
      </CardHeader>
      <CardContent>
        {status.isError ? (
          <QueryError
            title="No se pudo consultar el estado de los canales."
            error={status.error}
            onRetry={() => void status.refetch()}
            retrying={status.isFetching}
          />
        ) : status.isPending ? (
          <p className="text-sm text-muted-foreground">Consultando…</p>
        ) : (
          <ul className="flex flex-col gap-2 text-sm">
            <li className="flex items-center gap-2">
              <span className="w-44 text-muted-foreground">En la aplicación</span>
              <ToneBadge tone="success">Disponible</ToneBadge>
            </li>
            <li className="flex items-center gap-2">
              <span className="w-44 text-muted-foreground">Correo (SMTP)</span>
              {status.data.email.configured ? (
                <ToneBadge tone="success">SMTP configurado</ToneBadge>
              ) : (
                <ToneBadge tone="warning">SMTP no configurado</ToneBadge>
              )}
            </li>
            <li className="flex items-center gap-2">
              <span className="w-44 text-muted-foreground">Webhooks activos</span>
              <span className="font-medium">{status.data.webhooks.endpoints_active}</span>
            </li>
            {!status.data.email.configured && (
              <li className="text-xs text-muted-foreground">
                Sin SMTP no se envían correos: las entregas por email quedan omitidas.
              </li>
            )}
          </ul>
        )}
      </CardContent>
    </Card>
  )
}

function testSummary(result: IntegrationTestResult): { ok: boolean; text: string } {
  const ok = result.ok ?? result.success ?? result.status === "SENT"
  const parts: string[] = [ok ? "Prueba exitosa." : "La prueba falló."]
  if (result.status_code != null) parts.push(`Código HTTP ${result.status_code}.`)
  const error = result.error ?? result.last_error
  if (error) parts.push(error)
  if (result.message && !error) parts.push(result.message)
  if (result.duration_ms != null) parts.push(`${result.duration_ms} ms.`)
  return { ok, text: parts.join(" ") }
}

function EndpointsCard() {
  const [page, setPage] = useState(1)
  const list = useIntegrationEndpoints({ page, page_size: 20 })
  const save = useSaveIntegrationEndpoint()
  const customerOptions = useCustomerOptions()
  const customerName = (id: string) =>
    customerOptions.options.find((option) => option.value === id)?.label ?? id
  const test = useTestIntegrationEndpoint()
  const [creating, setCreating] = useState(false)
  const [editing, setEditing] = useState<IntegrationEndpoint | null>(null)
  const [confirm, setConfirm] = useState<ConfirmRequest | null>(null)
  const [results, setResults] = useState<Record<string, { ok: boolean; text: string }>>({})

  const runTest = (id: string) => {
    setResults((current) => Object.fromEntries(Object.entries(current).filter(([k]) => k !== id)))
    test.mutate(id, {
      onSuccess: (result) => setResults((current) => ({ ...current, [id]: testSummary(result) })),
      onError: (error) =>
        setResults((current) => ({
          ...current,
          [id]: { ok: false, text: `La prueba falló. ${describeApiError(error)}` },
        })),
    })
  }

  const toggle = (endpoint: IntegrationEndpoint) => {
    const activate = !endpoint.is_active
    setConfirm({
      title: activate ? `¿Activar ${endpoint.name}?` : `¿Desactivar ${endpoint.name}?`,
      description: activate
        ? "Volverá a recibir los eventos configurados."
        : "Dejará de recibir eventos nuevos. Las entregas pendientes no se envían mientras esté inactivo.",
      confirmLabel: activate ? "Activar" : "Desactivar",
      destructive: !activate,
      onConfirm: () => save.mutateAsync({ id: endpoint.id, body: { is_active: activate } }),
    })
  }

  return (
    <Card className="gap-0 py-0">
      <CardHeader className="flex flex-row items-center justify-between border-b py-4">
        <CardTitle className="text-base">Endpoints de webhook</CardTitle>
        <Button size="sm" onClick={() => setCreating(true)}>
          <Plus aria-hidden="true" />
          Nuevo endpoint
        </Button>
      </CardHeader>
      <CardContent className="px-0">
        {list.isError ? (
          <div className="p-4">
            <QueryError
              title="No se pudieron cargar los endpoints."
              error={list.error}
              onRetry={() => void list.refetch()}
              retrying={list.isFetching}
            />
          </div>
        ) : !list.isPending && list.data.items.length === 0 ? (
          <EmptyState title="Todavía no hay endpoints configurados." />
        ) : (
          <Table aria-label="Endpoints de integración">
            <TableHeader className="bg-muted/40">
              <TableRow className="hover:bg-transparent">
                <TableHead className="px-4">Endpoint</TableHead>
                <TableHead className="hidden px-4 md:table-cell">Cliente</TableHead>
                <TableHead className="hidden px-4 lg:table-cell">Secreto (variable)</TableHead>
                <TableHead className="px-4">Estado</TableHead>
                <TableHead className="px-4 text-right">Acciones</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {list.isPending ? (
                <TableSkeletonRows columns={5} />
              ) : (
                list.data.items.map((endpoint) => {
                  const result = results[endpoint.id]
                  return (
                    <TableRow key={endpoint.id} data-testid={`integration-endpoint-${endpoint.id}`}>
                      <TableCell className="px-4 py-3">
                        <div className="flex flex-col gap-0.5">
                          <span className="font-medium">{endpoint.name}</span>
                          <span className="font-mono text-xs break-all text-muted-foreground">
                            {endpoint.url}
                          </span>
                          <span className="text-xs text-muted-foreground">
                            {endpoint.event_types.map(eventLabel).join(", ") || "Sin eventos"}
                          </span>
                          {result && (
                            <span
                              role="status"
                              data-testid={`integration-test-result-${endpoint.id}`}
                              className={
                                result.ok
                                  ? "text-xs text-emerald-700 dark:text-emerald-300"
                                  : "text-xs text-destructive"
                              }
                            >
                              {result.text}
                            </span>
                          )}
                        </div>
                      </TableCell>
                      <TableCell className="hidden px-4 py-3 md:table-cell">
                        {endpoint.customer?.business_name ?? customerName(endpoint.customer_id)}
                      </TableCell>
                      <TableCell className="hidden px-4 py-3 font-mono text-xs lg:table-cell">
                        {endpoint.secret_env ?? "—"}
                      </TableCell>
                      <TableCell className="px-4 py-3">
                        <ActiveBadge active={endpoint.is_active} />
                      </TableCell>
                      <TableCell className="px-4 py-3">
                        <div className="flex justify-end gap-2">
                          <Button
                            size="sm"
                            variant="outline"
                            data-testid={`integration-test-${endpoint.id}`}
                            disabled={test.isPending && test.variables === endpoint.id}
                            onClick={() => runTest(endpoint.id)}
                            aria-label={`Probar ${endpoint.name}`}
                          >
                            <Play aria-hidden="true" />
                            Probar
                          </Button>
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => setEditing(endpoint)}
                            aria-label={`Editar ${endpoint.name}`}
                          >
                            <Pencil aria-hidden="true" />
                            Editar
                          </Button>
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => toggle(endpoint)}
                            aria-label={`${endpoint.is_active ? "Desactivar" : "Activar"} ${endpoint.name}`}
                          >
                            <Power aria-hidden="true" />
                            {endpoint.is_active ? "Desactivar" : "Activar"}
                          </Button>
                        </div>
                      </TableCell>
                    </TableRow>
                  )
                })
              )}
            </TableBody>
          </Table>
        )}
      </CardContent>
      {list.data && list.data.total > list.data.page_size && (
        <div className="border-t px-4 py-3">
          <PaginationBar
            page={list.data.page}
            pages={list.data.pages}
            pageSize={list.data.page_size}
            total={list.data.total}
            onPageChange={setPage}
            disabled={list.isFetching}
          />
        </div>
      )}
      <EndpointDialog open={creating} endpoint={null} onOpenChange={setCreating} />
      <EndpointDialog
        open={editing !== null}
        endpoint={editing}
        onOpenChange={(open) => !open && setEditing(null)}
      />
      <ConfirmDialog request={confirm} onClose={() => setConfirm(null)} />
    </Card>
  )
}

function DeliveriesCard() {
  const [page, setPage] = useState(1)
  const [status, setStatus] = useState("")
  const list = useIntegrationDeliveries({
    page,
    page_size: 20,
    status: (status || undefined) as DeliveryStatus | undefined,
  })
  const retry = useRetryIntegrationDelivery()

  return (
    <Card className="gap-0 py-0">
      <CardHeader className="flex flex-col gap-3 border-b py-4 sm:flex-row sm:items-center sm:justify-between">
        <CardTitle className="text-base">Entregas</CardTitle>
        <FilterSelect
          label="Estado de la entrega"
          allLabel="Todos los estados"
          value={status}
          options={STATUS_OPTIONS}
          onChange={(value) => {
            setStatus(value)
            setPage(1)
          }}
        />
      </CardHeader>
      <CardContent className="px-0">
        {retry.isError && (
          <p role="alert" className="px-4 pt-3 text-sm text-destructive">
            {describeApiError(retry.error)}
          </p>
        )}
        {list.isError ? (
          <div className="p-4">
            <QueryError
              title="No se pudieron cargar las entregas."
              error={list.error}
              onRetry={() => void list.refetch()}
              retrying={list.isFetching}
            />
          </div>
        ) : !list.isPending && list.data.items.length === 0 ? (
          <EmptyState title="No hay entregas que coincidan." />
        ) : (
          <Table aria-label="Entregas de integración" data-testid="integration-deliveries-table">
            <TableHeader className="bg-muted/40">
              <TableRow className="hover:bg-transparent">
                <TableHead className="px-4">Endpoint / evento</TableHead>
                <TableHead className="px-4">Estado</TableHead>
                <TableHead className="px-4">Intentos</TableHead>
                <TableHead className="hidden px-4 md:table-cell">Próximo intento</TableHead>
                <TableHead className="hidden px-4 md:table-cell">Último error</TableHead>
                <TableHead className="px-4 text-right">Acciones</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {list.isPending ? (
                <TableSkeletonRows columns={6} />
              ) : (
                list.data.items.map((delivery) => (
                  <TableRow key={delivery.id} data-testid={`integration-delivery-${delivery.id}`}>
                    <TableCell className="px-4 py-3">
                      <div className="flex flex-col gap-0.5">
                        <span className="font-medium">
                          {delivery.endpoint_name ?? delivery.endpoint_id}
                        </span>
                        {delivery.event_type && (
                          <span className="text-xs text-muted-foreground">
                            {eventLabel(delivery.event_type)}
                          </span>
                        )}
                      </div>
                    </TableCell>
                    <TableCell className="px-4 py-3">
                      <ToneBadge tone={STATUS_TONES[delivery.status] ?? "neutral"}>
                        {DELIVERY_STATUS_LABELS[delivery.status] ?? delivery.status}
                      </ToneBadge>
                    </TableCell>
                    <TableCell className="px-4 py-3">{delivery.attempts}</TableCell>
                    <TableCell className="hidden px-4 py-3 md:table-cell">
                      {formatDateTime(delivery.next_attempt_at)}
                    </TableCell>
                    <TableCell className="hidden max-w-64 px-4 py-3 text-xs md:table-cell">
                      {delivery.last_error ? (
                        <span className="break-words text-destructive">
                          {delivery.last_status_code != null && `[${delivery.last_status_code}] `}
                          {delivery.last_error}
                        </span>
                      ) : (
                        "—"
                      )}
                    </TableCell>
                    <TableCell className="px-4 py-3">
                      <div className="flex justify-end">
                        {delivery.status === "FAILED" && (
                          <Button
                            size="sm"
                            variant="outline"
                            data-testid={`integration-retry-${delivery.id}`}
                            disabled={retry.isPending && retry.variables === delivery.id}
                            onClick={() => retry.mutate(delivery.id)}
                          >
                            <RotateCcw aria-hidden="true" />
                            Reintentar
                          </Button>
                        )}
                      </div>
                    </TableCell>
                  </TableRow>
                ))
              )}
            </TableBody>
          </Table>
        )}
      </CardContent>
      {list.data && list.data.total > 0 && (
        <div className="border-t px-4 py-3">
          <PaginationBar
            page={list.data.page}
            pages={list.data.pages}
            pageSize={list.data.page_size}
            total={list.data.total}
            onPageChange={setPage}
            disabled={list.isFetching}
          />
        </div>
      )}
    </Card>
  )
}

/** `/integraciones`: webhooks salientes, entregas y estado de canales (`integrations.manage`). */
export function IntegrationsPage() {
  return (
    <div data-testid="integrations-page" className="flex flex-col gap-6">
      <PageHeader
        title="Integraciones"
        description="Webhooks salientes por cliente, entregas con reintento y estado de los canales."
      />
      <StatusCard />
      <EndpointsCard />
      <DeliveriesCard />
    </div>
  )
}
