import { ArrowLeft, Pencil, Plus, Power } from "lucide-react"
import { useState } from "react"
import { Link } from "react-router"

import { ActiveBadge } from "@/components/active-badge"
import { ConfirmDialog, type ConfirmRequest } from "@/components/confirm-dialog"
import { EmptyState, QueryError, TableSkeletonRows } from "@/components/data-states"
import { PageHeader } from "@/components/page-header"
import { StatusFilter } from "@/components/status-filter"
import { ToneBadge } from "@/components/status-badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { IncidentPriorityBadge } from "@/components/incident-badges"
import { IncidentTypeDialog } from "@/features/incidents/incident-type-dialog"
import { useIncidentTypes, useSetIncidentTypeActive } from "@/features/incidents/use-incidents"
import type { ActiveFilter } from "@/hooks/use-list-params"
import type { IncidentType } from "@/types/incidents"

/** `/incidencias/tipos`: configuración de tipos (solo internos con `incidents.configure`). */
export function IncidentTypesPage() {
  const { data, error, isPending, isError, isFetching, refetch } = useIncidentTypes()
  const setActive = useSetIncidentTypeActive()
  const [status, setStatus] = useState<ActiveFilter>("all")
  const [editing, setEditing] = useState<IncidentType | null>(null)
  const [creating, setCreating] = useState(false)
  const [confirm, setConfirm] = useState<ConfirmRequest | null>(null)

  const items = (data ?? []).filter(
    (type) => status === "all" || (status === "active" ? type.is_active : !type.is_active)
  )

  const toggle = (type: IncidentType) => {
    const activate = !type.is_active
    setConfirm({
      title: activate ? `¿Reactivar el tipo ${type.name}?` : `¿Desactivar el tipo ${type.name}?`,
      description: activate
        ? "Volverá a estar disponible para reportar incidencias."
        : "No se podrá usar en incidencias nuevas. Las existentes no cambian. Un tipo del sistema con incidencias abiertas no se puede desactivar.",
      confirmLabel: activate ? "Reactivar" : "Desactivar",
      destructive: !activate,
      onConfirm: () => setActive.mutateAsync({ id: type.id, active: activate }),
    })
  }

  return (
    <div className="flex flex-col gap-6">
      <Button variant="ghost" size="sm" asChild className="w-fit">
        <Link to="/incidencias">
          <ArrowLeft aria-hidden="true" />
          Incidencias
        </Link>
      </Button>
      <PageHeader
        title="Tipos de incidencia"
        description="Clasificación de las incidencias, prioridad por defecto y aprobación de cierre."
        actions={
          <Button onClick={() => setCreating(true)}>
            <Plus aria-hidden="true" />
            Nuevo tipo
          </Button>
        }
      />
      <Card className="gap-0 py-0">
        <div className="border-b px-4 py-4">
          <StatusFilter value={status} onChange={setStatus} />
        </div>
        <CardContent className="px-0">
          {isError ? (
            <div className="p-4">
              <QueryError
                title="No se pudieron cargar los tipos."
                error={error}
                onRetry={() => void refetch()}
                retrying={isFetching}
              />
            </div>
          ) : !isPending && items.length === 0 ? (
            <EmptyState title="No hay tipos que coincidan." />
          ) : (
            <Table aria-label="Tipos de incidencia">
              <TableHeader className="bg-muted/40">
                <TableRow className="hover:bg-transparent">
                  <TableHead className="px-4">Tipo</TableHead>
                  <TableHead className="hidden px-4 md:table-cell">Prioridad</TableHead>
                  <TableHead className="hidden px-4 md:table-cell">Cierre</TableHead>
                  <TableHead className="px-4">Estado</TableHead>
                  <TableHead className="px-4 text-right">Acciones</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {isPending ? (
                  <TableSkeletonRows columns={5} />
                ) : (
                  items.map((type) => (
                    <TableRow key={type.id}>
                      <TableCell className="px-4 py-3">
                        <div className="flex flex-col gap-0.5">
                          <span className="font-medium">
                            {type.name}
                            {type.is_system && (
                              <ToneBadge tone="neutral" className="ml-2">
                                Sistema
                              </ToneBadge>
                            )}
                          </span>
                          <span className="font-mono text-xs text-muted-foreground">
                            {type.code}
                          </span>
                          {type.description && (
                            <span className="text-xs text-muted-foreground">
                              {type.description}
                            </span>
                          )}
                        </div>
                      </TableCell>
                      <TableCell className="hidden px-4 py-3 md:table-cell">
                        <IncidentPriorityBadge priority={type.default_priority} />
                      </TableCell>
                      <TableCell className="hidden px-4 py-3 md:table-cell">
                        {type.requires_closure_approval ? "Requiere aprobación" : "Directo"}
                      </TableCell>
                      <TableCell className="px-4 py-3">
                        <ActiveBadge active={type.is_active} />
                      </TableCell>
                      <TableCell className="px-4 py-3">
                        <div className="flex justify-end gap-2">
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => setEditing(type)}
                            aria-label={`Editar ${type.name}`}
                          >
                            <Pencil aria-hidden="true" />
                            Editar
                          </Button>
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => toggle(type)}
                            aria-label={`${type.is_active ? "Desactivar" : "Reactivar"} ${type.name}`}
                          >
                            <Power aria-hidden="true" />
                            {type.is_active ? "Desactivar" : "Reactivar"}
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
      </Card>
      <IncidentTypeDialog open={creating} type={null} onOpenChange={setCreating} />
      <IncidentTypeDialog
        open={editing !== null}
        type={editing}
        onOpenChange={(open) => !open && setEditing(null)}
      />
      <ConfirmDialog request={confirm} onClose={() => setConfirm(null)} />
    </div>
  )
}
