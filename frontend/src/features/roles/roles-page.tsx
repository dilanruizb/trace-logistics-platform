import { KeyRound, Plus } from "lucide-react"
import { useState } from "react"

import { ActiveBadge } from "@/components/active-badge"
import { EmptyState, QueryError, TableSkeletonRows } from "@/components/data-states"
import { PageHeader } from "@/components/page-header"
import { Badge } from "@/components/ui/badge"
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
import { useAuth } from "@/features/auth/auth-context"
import { RoleCreateDialog } from "@/features/roles/role-create-dialog"
import { RolePermissionsDialog } from "@/features/roles/role-permissions-dialog"
import { useRoles } from "@/features/roles/use-roles"
import type { Role } from "@/types/roles"

export function RolesPage() {
  const { hasPermission } = useAuth()
  const canManage = hasPermission("roles.manage")
  const roles = useRoles()
  const [creating, setCreating] = useState(false)
  const [selectedId, setSelectedId] = useState<number | null>(null)
  // El rol se toma de la lista vigente para reflejar los cambios guardados.
  const selected: Role | null = roles.data?.find((role) => role.id === selectedId) ?? null

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Roles y permisos"
        description="Roles del sistema y los permisos que otorga cada uno."
        actions={
          canManage && (
            <Button data-testid="role-create-button" onClick={() => setCreating(true)}>
              <Plus aria-hidden="true" />
              Nuevo rol
            </Button>
          )
        }
      />
      <Card className="gap-0 py-0">
        <CardContent className="px-0">
          {roles.isError ? (
            <div className="p-4">
              <QueryError
                title="No se pudieron cargar los roles."
                error={roles.error}
                onRetry={() => void roles.refetch()}
                retrying={roles.isFetching}
              />
            </div>
          ) : !roles.isPending && roles.data.length === 0 ? (
            <EmptyState title="Todavía no hay roles." />
          ) : (
            <Table aria-label="Roles" data-testid="roles-table">
              <TableHeader className="bg-muted/40">
                <TableRow className="hover:bg-transparent">
                  <TableHead className="px-4">Rol</TableHead>
                  <TableHead className="hidden px-4 md:table-cell">Descripción</TableHead>
                  <TableHead className="px-4">Tipo</TableHead>
                  <TableHead className="px-4">Estado</TableHead>
                  <TableHead className="px-4">Permisos</TableHead>
                  <TableHead className="px-4 text-right">Acciones</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {roles.isPending ? (
                  <TableSkeletonRows columns={6} />
                ) : (
                  roles.data.map((role) => (
                    <TableRow key={role.id} data-testid={`role-row-${role.id}`}>
                      <TableCell className="px-4 py-3 font-mono text-xs font-medium">
                        {role.name}
                      </TableCell>
                      <TableCell className="hidden px-4 py-3 text-muted-foreground md:table-cell">
                        {role.description ?? "—"}
                      </TableCell>
                      <TableCell className="px-4 py-3">
                        <Badge variant={role.is_system_role ? "secondary" : "outline"}>
                          {role.is_system_role ? "Sistema" : "Personalizado"}
                        </Badge>
                      </TableCell>
                      <TableCell className="px-4 py-3">
                        <ActiveBadge active={role.is_active} />
                      </TableCell>
                      <TableCell className="px-4 py-3">{role.permissions.length}</TableCell>
                      <TableCell className="px-4 py-3">
                        <div className="flex justify-end">
                          <Button
                            size="sm"
                            variant="outline"
                            data-testid={`role-permissions-${role.id}`}
                            onClick={() => setSelectedId(role.id)}
                            aria-label={`${canManage && !role.is_system_role ? "Editar permisos de" : "Ver permisos de"} ${role.name}`}
                          >
                            <KeyRound aria-hidden="true" />
                            {canManage && !role.is_system_role ? "Editar permisos" : "Ver permisos"}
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
      <RoleCreateDialog open={creating} onOpenChange={setCreating} />
      <RolePermissionsDialog
        role={selected}
        canManage={canManage}
        onClose={() => setSelectedId(null)}
      />
    </div>
  )
}
