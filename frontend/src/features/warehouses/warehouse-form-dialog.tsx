import { zodResolver } from "@hookform/resolvers/zod"
import { LoaderCircle } from "lucide-react"
import { useMemo, useState } from "react"
import { useForm } from "react-hook-form"

import { FormErrorAlert, SelectField, TextField, TextareaField } from "@/components/form-fields"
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
import { Separator } from "@/components/ui/separator"
import { useLocationOptions } from "@/features/locations/use-locations"
import {
  WAREHOUSE_CODE_FIELDS,
  WAREHOUSE_FIELDS,
  warehouseSchema,
  type WarehouseFormInput,
  type WarehouseFormValues,
} from "@/features/warehouses/warehouse-schema"
import { useSaveWarehouse } from "@/features/warehouses/use-warehouses"
import { applyApiErrors } from "@/lib/form-errors"
import { changedFields } from "@/lib/zod-helpers"
import type { Warehouse, WarehouseUpdate } from "@/types/warehouses"

interface WarehouseFormDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  warehouse?: Warehouse
  onSaved?: (warehouse: Warehouse) => void
}

function toInput(warehouse: Warehouse | undefined): WarehouseFormInput {
  return {
    code: warehouse?.code ?? "",
    name: warehouse?.name ?? "",
    address: warehouse?.address ?? "",
    city: warehouse?.city ?? "",
    province: warehouse?.province ?? "",
    country_code: warehouse?.country_code ?? "AR",
    default_receiving_location_id: warehouse?.settings.default_receiving_location_id ?? "",
    settings_notes: warehouse?.settings.notes ?? "",
  }
}

function WarehouseForm({
  warehouse,
  onDone,
  onSaved,
}: {
  warehouse?: Warehouse
  onDone: () => void
  onSaved?: (warehouse: Warehouse) => void
}) {
  const editing = warehouse !== undefined
  const [formError, setFormError] = useState<string | null>(null)
  const schema = useMemo(() => warehouseSchema(!editing), [editing])
  const form = useForm<WarehouseFormInput, unknown, WarehouseFormValues>({
    resolver: zodResolver(schema),
    defaultValues: toInput(warehouse),
  })
  const save = useSaveWarehouse()
  // La ubicación de recepción por defecto solo existe una vez creado el depósito.
  const locations = useLocationOptions({
    warehouseId: warehouse?.id,
    storableOnly: true,
    enabled: editing,
  })

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    const { code, default_receiving_location_id, settings_notes, ...rest } = values
    const settings = { default_receiving_location_id, notes: settings_notes }
    try {
      let saved: Warehouse
      if (warehouse) {
        const body: WarehouseUpdate = changedFields(warehouse, rest)
        const settingsChanged =
          (warehouse.settings.default_receiving_location_id ?? null) !==
            default_receiving_location_id || (warehouse.settings.notes ?? null) !== settings_notes
        if (settingsChanged) body.settings = settings
        saved =
          Object.keys(body).length > 0
            ? await save.mutateAsync({ id: warehouse.id, body })
            : warehouse
      } else {
        saved = await save.mutateAsync({
          body: { code, ...rest, settings: { notes: settings_notes } },
        })
      }
      onDone()
      onSaved?.(saved)
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: WAREHOUSE_FIELDS,
          codeFields: WAREHOUSE_CODE_FIELDS,
          fieldAliases: {
            "settings.default_receiving_location_id": "default_receiving_location_id",
            "settings.notes": "settings_notes",
          },
        })
      )
    }
  })

  return (
    <Form {...form}>
      <form noValidate onSubmit={onSubmit} className="flex flex-col gap-4" aria-label="Depósito">
        <FormErrorAlert message={formError} />
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField
            control={form.control}
            name="code"
            label="Código"
            required={!editing}
            disabled={editing}
            readOnly={editing}
            autoFocus={!editing}
            autoComplete="off"
            inputClassName="font-mono uppercase"
            description={
              editing ? "El código no se puede modificar." : "Único. Se guarda en mayúsculas."
            }
          />
          <TextField
            control={form.control}
            name="name"
            label="Nombre"
            required
            autoFocus={editing}
          />
          <TextField
            control={form.control}
            name="address"
            label="Dirección"
            className="sm:col-span-2"
          />
          <TextField control={form.control} name="city" label="Ciudad" />
          <TextField control={form.control} name="province" label="Provincia" />
          <TextField
            control={form.control}
            name="country_code"
            label="País"
            required
            maxLength={2}
            inputClassName="font-mono uppercase"
            description="Código ISO de 2 letras."
          />
        </div>
        <Separator />
        <p className="text-sm font-medium">Configuración</p>
        {editing ? (
          <SelectField
            control={form.control}
            name="default_receiving_location_id"
            label="Ubicación de recepción por defecto"
            placeholder={
              locations.isLoading ? "Cargando ubicaciones…" : "Sin ubicación por defecto"
            }
            options={locations.options}
            description="Ubicación almacenable que se propone al registrar recepciones."
          />
        ) : (
          <p className="text-sm text-muted-foreground">
            La ubicación de recepción por defecto se elige después de crear las ubicaciones.
          </p>
        )}
        <TextareaField
          control={form.control}
          name="settings_notes"
          label="Observaciones"
          rows={2}
        />
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDone} disabled={save.isPending}>
            Cancelar
          </Button>
          <Button type="submit" disabled={save.isPending}>
            {save.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            {editing ? "Guardar cambios" : "Crear depósito"}
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

/** Alta y edición de depósitos. */
export function WarehouseFormDialog({
  open,
  onOpenChange,
  warehouse,
  onSaved,
}: WarehouseFormDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{warehouse ? "Editar depósito" : "Nuevo depósito"}</DialogTitle>
          <DialogDescription>
            {warehouse
              ? `${warehouse.code} · ${warehouse.name}`
              : "Los depósitos agrupan las ubicaciones donde se guarda la mercadería."}
          </DialogDescription>
        </DialogHeader>
        {open && (
          <WarehouseForm
            warehouse={warehouse}
            onDone={() => onOpenChange(false)}
            onSaved={onSaved}
          />
        )}
      </DialogContent>
    </Dialog>
  )
}
