import { LoaderCircle } from "lucide-react"
import { useState } from "react"

import { ConfirmDialog, type ConfirmRequest } from "@/components/confirm-dialog"
import { QueryError } from "@/components/data-states"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { PermissionPicker } from "@/features/roles/permission-picker"
import { usePermissionCatalog, useSetRolePermissions } from "@/features/roles/use-roles"
import type { Role } from "@/types/roles"

function PermissionsBody({
  role,
  canManage,
  onDone,
}: {
  role: Role
  canManage: boolean
  onDone: () => void
}) {
  const catalog = usePermissionCatalog()
  const save = useSetRolePermissions()
  const [codes, setCodes] = useState<string[]>(role.permissions)
  const [confirm, setConfirm] = useState<ConfirmRequest | null>(null)
  const editable = canManage && !role.is_system_role
  const changed =
    codes.length !== role.permissions.length || codes.some((c) => !role.permissions.includes(c))

  const requestSave = () =>
    setConfirm({
      title: `¿Guardar los permisos de ${role.name}?`,
      description: `El rol quedará con ${codes.length} permisos. El cambio se aplica a todos los usuarios que tengan este rol y queda registrado en auditoría.`,
      confirmLabel: "Guardar permisos",
      onConfirm: async () => {
        await save.mutateAsync({ id: role.id, codes })
        onDone()
      },
    })

  return (
    <>
      {role.is_system_role && (
        <Alert data-testid="role-system-notice">
          <AlertDescription>
            Es un rol de sistema: sus permisos se muestran solo en lectura y no se pueden modificar.
          </AlertDescription>
        </Alert>
      )}
      {catalog.isError ? (
        <QueryError
          title="No se pudo cargar el catálogo de permisos."
          error={catalog.error}
          onRetry={() => void catalog.refetch()}
          retrying={catalog.isFetching}
        />
      ) : catalog.isPending ? (
        <p className="text-sm text-muted-foreground">Cargando permisos…</p>
      ) : (
        <PermissionPicker
          catalog={catalog.data}
          value={codes}
          onChange={setCodes}
          readOnly={!editable}
        />
      )}
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onDone} disabled={save.isPending}>
          {editable ? "Cancelar" : "Cerrar"}
        </Button>
        {editable && (
          <Button
            type="button"
            data-testid="role-permissions-save"
            disabled={!changed || !catalog.data || save.isPending}
            onClick={requestSave}
          >
            {save.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            Guardar permisos
          </Button>
        )}
      </DialogFooter>
      <ConfirmDialog request={confirm} onClose={() => setConfirm(null)} />
    </>
  )
}

/** Permisos de un rol agrupados por módulo: solo lectura, o editables con `roles.manage`. */
export function RolePermissionsDialog({
  role,
  canManage,
  onClose,
}: {
  role: Role | null
  canManage: boolean
  onClose: () => void
}) {
  return (
    <Dialog open={role !== null} onOpenChange={(open) => !open && onClose()}>
      {role && (
        <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>Permisos de {role.name}</DialogTitle>
            <DialogDescription>{role.description ?? "Sin descripción."}</DialogDescription>
          </DialogHeader>
          <PermissionsBody key={role.id} role={role} canManage={canManage} onDone={onClose} />
        </DialogContent>
      )}
    </Dialog>
  )
}
