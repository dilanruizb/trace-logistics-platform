import { zodResolver } from "@hookform/resolvers/zod"
import { LoaderCircle } from "lucide-react"
import { useState } from "react"
import { Controller, useForm } from "react-hook-form"

import { QueryError } from "@/components/data-states"
import { FormErrorAlert, TextField, TextareaField } from "@/components/form-fields"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Form } from "@/components/ui/form"
import { PermissionPicker } from "@/features/roles/permission-picker"
import { roleSchema, type RoleFormValues } from "@/features/roles/role-schema"
import { useCreateRole, usePermissionCatalog } from "@/features/roles/use-roles"
import { applyApiErrors } from "@/lib/form-errors"

function CreateForm({ onDone }: { onDone: () => void }) {
  const create = useCreateRole()
  const catalog = usePermissionCatalog()
  const [formError, setFormError] = useState<string | null>(null)
  const form = useForm<RoleFormValues>({
    resolver: zodResolver(roleSchema),
    defaultValues: { name: "", description: "", permission_codes: [] },
  })
  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    try {
      await create.mutateAsync({
        name: values.name,
        description: values.description || null,
        permission_codes: values.permission_codes,
      })
      onDone()
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: ["name", "description", "permission_codes"],
          codeFields: { role_name_exists: "name" },
        })
      )
    }
  })

  return (
    <Form {...form}>
      <form noValidate onSubmit={onSubmit} className="flex flex-col gap-4" aria-label="Nuevo rol">
        <FormErrorAlert message={formError} />
        <TextField
          control={form.control}
          name="name"
          label="Nombre"
          required
          maxLength={50}
          autoComplete="off"
          inputClassName="font-mono"
          placeholder="JEFE_DEPOSITO"
          description="Mayúsculas, números y guion bajo."
        />
        <TextareaField control={form.control} name="description" label="Descripción" />
        <div className="flex flex-col gap-2">
          <span className="text-sm font-medium">Permisos</span>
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
            <Controller
              control={form.control}
              name="permission_codes"
              render={({ field, fieldState }) => (
                <>
                  <PermissionPicker
                    catalog={catalog.data}
                    value={field.value}
                    onChange={field.onChange}
                  />
                  {fieldState.error && (
                    <p role="alert" className="text-sm text-destructive">
                      {fieldState.error.message}
                    </p>
                  )}
                </>
              )}
            />
          )}
        </div>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDone} disabled={create.isPending}>
            Cancelar
          </Button>
          <Button type="submit" data-testid="role-create-submit" disabled={create.isPending}>
            {create.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            Crear rol
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

/** Alta de un rol (no de sistema) con sus permisos iniciales. */
export function RoleCreateDialog({
  open,
  onOpenChange,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && (
        <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>Nuevo rol</DialogTitle>
            <DialogDescription>
              Solo podés otorgar permisos que vos mismo tenés. El rol se crea activo.
            </DialogDescription>
          </DialogHeader>
          <CreateForm onDone={() => onOpenChange(false)} />
        </DialogContent>
      )}
    </Dialog>
  )
}
