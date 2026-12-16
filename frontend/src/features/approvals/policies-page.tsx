import { ArrowLeft, Pencil, Plus, Power, PowerOff, ShieldCheck } from "lucide-react"
import { useState } from "react"
import { Link } from "react-router"

import { ActiveBadge } from "@/components/active-badge"
import { ConfirmDialog, type ConfirmRequest } from "@/components/confirm-dialog"
import { EmptyState, QueryError, TableSkeletonRows } from "@/components/data-states"
import { FilterSelect } from "@/components/filter-select"
import { PageHeader } from "@/components/page-header"
import { PaginationBar } from "@/components/pagination-bar"
import { StatusFilter } from "@/components/status-filter"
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
import { PolicyFormDialog } from "@/features/approvals/policy-form-dialog"
import {
  useApprovalPolicies,
  useSetApprovalPolicyActive,
} from "@/features/approvals/use-approval-policies"
import { useCustomerOptions } from "@/features/customers/use-customers"
import { useAuth } from "@/features/auth/auth-context"
import { useListSearchParams } from "@/hooks/use-list-params"
import { usePageClamp } from "@/hooks/use-page-clamp"
import { optionsFrom } from "@/lib/catalog-labels"
import { enumFilter } from "@/lib/filters"
import { pluralize } from "@/lib/format"
import { REQUEST_TYPE_LABELS } from "@/lib/order-labels"
import { cn } from "@/lib/utils"
import { REQUEST_TYPES, type ApprovalPolicy } from "@/types/requests"

export const POLICIES_PAGE_SIZE = 20
const TYPE_OPTIONS = optionsFrom(REQUEST_TYPE_LABELS, REQUEST_TYPES)

function customerName(policy: ApprovalPolicy): string {
  if (policy.customer_id === null) return "Todos los clientes"
  return policy.customer_name ?? policy.customer_id
}

export function PoliciesPage() {
  const { hasPermission } = useAuth()
  const canFilterCustomer = hasPermission("customers.read")
  const list = useListSearchParams(["cliente", "tipo"] as const)
  const { update, filters } = list
  const query = useApprovalPolicies({
    page: list.page,
    page_size: POLICIES_PAGE_SIZE,
    customer_id: filters.cliente || undefined,
    request_type: enumFilter(filters.tipo, REQUEST_TYPES),
    is_active: list.isActive,
  })
  usePageClamp(query.data, query.isPlaceholderData, list.page, (page) => update({ page }))
  const customers = useCustomerOptions({ enabled: canFilterCustomer })
  const setActive = useSetApprovalPolicyActive()
  const [editing, setEditing] = useState<ApprovalPolicy | null>(null)
  const [creating, setCreating] = useState(false)
  const [confirm, setConfirm] = useState<ConfirmRequest | null>(null)

  const policies = query.data?.items ?? []

  return (
    <div className="flex flex-col gap-6">
      <Button variant="ghost" size="sm" asChild className="w-fit">
        <Link to="/aprobaciones">
          <ArrowLeft aria-hidden="true" />
          Aprobaciones pendientes
        </Link>
      </Button>
      <PageHeader
        title="Políticas de aprobación"
        description="Cuántas aprobaciones necesita cada solicitud según el cliente y el tipo."
        actions={
          <Button onClick={() => setCreating(true)}>
            <Plus aria-hidden="true" />
            Nueva política
          </Button>
        }
      />
      <Card className="gap-0 py-0">
        <CardHeader className="flex flex-col gap-3 border-b px-4 py-4 [.border-b]:pb-4">
          <div className="flex w-full flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
            {canFilterCustomer && (
              <FilterSelect
                label="Filtrar por cliente"
                allLabel="Todos los clientes"
                value={filters.cliente}
                options={customers.options}
                onChange={(cliente) => update({ filters: { cliente } })}
              />
            )}
            <FilterSelect
              label="Filtrar por tipo"
              allLabel="Todos los tipos"
              value={filters.tipo}
              options={TYPE_OPTIONS}
              onChange={(tipo) => update({ filters: { tipo } })}
            />
            <StatusFilter value={list.status} onChange={(status) => update({ status })} />
          </div>
          {query.data && (
            <p className="text-sm text-muted-foreground">
              {pluralize(query.data.total, "política", "políticas")}
            </p>
          )}
        </CardHeader>
        <CardContent className="px-0">
          {query.isPending && (
            <span role="status" className="sr-only">
              Cargando políticas…
            </span>
          )}
          {query.isError ? (
            <div className="p-4">
              <QueryError
                title="No se pudieron cargar las políticas de aprobación."
                error={query.error}
                onRetry={() => void query.refetch()}
                retrying={query.isFetching}
              />
            </div>
          ) : !query.isPending && policies.length === 0 ? (
            list.hasFilters ? (
              <EmptyState
                title="No hay políticas que coincidan con los filtros."
                action={
                  <Button variant="outline" size="sm" onClick={list.clearFilters}>
                    Limpiar filtros
                  </Button>
                }
              />
            ) : (
              <EmptyState
                icon={ShieldCheck}
                title="No hay políticas configuradas."
                description="Sin políticas, cada solicitud requiere 1 aprobación y no admite autoaprobación."
              />
            )
          ) : (
            <Table
              aria-label="Políticas de aprobación"
              aria-busy={query.isPending || query.isPlaceholderData}
              className={cn(query.isPlaceholderData && "opacity-60 transition-opacity")}
            >
              <TableHeader className="bg-muted/40">
                <TableRow className="hover:bg-transparent">
                  <TableHead className="px-4">Cliente</TableHead>
                  <TableHead className="px-4">Tipo</TableHead>
                  <TableHead className="px-4">Regla</TableHead>
                  <TableHead className="px-4">Estado</TableHead>
                  <TableHead className="px-4">
                    <span className="sr-only">Acciones</span>
                  </TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {query.isPending ? (
                  <TableSkeletonRows columns={5} />
                ) : (
                  policies.map((policy) => (
                    <TableRow key={policy.id}>
                      <TableCell className="max-w-64 truncate px-4 py-3">
                        {customerName(policy)}
                      </TableCell>
                      <TableCell className="px-4 py-3">
                        {policy.request_type
                          ? REQUEST_TYPE_LABELS[policy.request_type]
                          : "Todos los tipos"}
                      </TableCell>
                      <TableCell className="px-4 py-3 text-sm">
                        {policy.requires_approval
                          ? `${policy.required_approvals} ${
                              policy.required_approvals === 1 ? "aprobación" : "aprobaciones"
                            }${policy.allow_self_approval ? " · admite autoaprobación" : " · sin autoaprobación"}`
                          : "Sin aprobación (automática)"}
                      </TableCell>
                      <TableCell className="px-4 py-3">
                        <ActiveBadge active={policy.is_active} />
                      </TableCell>
                      <TableCell className="px-4 py-3">
                        <div className="flex justify-end gap-1">
                          <Button
                            variant="ghost"
                            size="icon-sm"
                            aria-label={`Editar política de ${customerName(policy)}`}
                            onClick={() => setEditing(policy)}
                          >
                            <Pencil aria-hidden="true" />
                          </Button>
                          <Button
                            variant="ghost"
                            size="icon-sm"
                            aria-label={`${policy.is_active ? "Desactivar" : "Activar"} política de ${customerName(policy)}`}
                            onClick={() =>
                              setConfirm({
                                title: policy.is_active
                                  ? "¿Desactivar la política?"
                                  : "¿Activar la política?",
                                description: policy.is_active
                                  ? "Las próximas solicitudes usarán la siguiente política más específica. Las ya enviadas no cambian."
                                  : "Las próximas solicitudes de su alcance usarán esta política.",
                                confirmLabel: policy.is_active ? "Desactivar" : "Activar",
                                destructive: policy.is_active,
                                onConfirm: () =>
                                  setActive.mutateAsync({
                                    id: policy.id,
                                    active: !policy.is_active,
                                  }),
                              })
                            }
                          >
                            {policy.is_active ? (
                              <PowerOff aria-hidden="true" />
                            ) : (
                              <Power aria-hidden="true" />
                            )}
                          </Button>
                        </div>
                      </TableCell>
                    </TableRow>
                  ))
                )}
              </TableBody>
            </Table>
          )}
        </CardContent>
        {query.data && !query.isError && query.data.total > 0 && (
          <CardFooter className="border-t px-4 py-3 [.border-t]:pt-3">
            <div className="w-full">
              <PaginationBar
                page={query.data.page}
                pages={query.data.pages}
                pageSize={query.data.page_size}
                total={query.data.total}
                onPageChange={(page) => update({ page })}
                disabled={query.isFetching}
              />
            </div>
          </CardFooter>
        )}
      </Card>
      <PolicyFormDialog
        open={creating}
        onOpenChange={setCreating}
        customerOptions={customers.options}
      />
      <PolicyFormDialog
        open={editing !== null}
        onOpenChange={(open) => !open && setEditing(null)}
        policy={editing ?? undefined}
        customerOptions={customers.options}
      />
      <ConfirmDialog request={confirm} onClose={() => setConfirm(null)} />
    </div>
  )
}
