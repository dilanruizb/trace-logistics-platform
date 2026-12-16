import { zodResolver } from "@hookform/resolvers/zod"
import { LoaderCircle } from "lucide-react"
import { useEffect, useMemo, useState } from "react"
import { useForm, useWatch } from "react-hook-form"

import { FieldMessage, FormErrorAlert, SelectField, TextField } from "@/components/form-fields"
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
import { useCustomerOptions, useCustomerScope } from "@/features/customers/use-customers"
import {
  canHaveChildren,
  hierarchyError,
  isStorableType,
  isValidParent,
  LOCATION_CODE_FIELDS,
  LOCATION_FIELDS,
  locationSchema,
  type LocationFormInput,
  type LocationFormValues,
} from "@/features/locations/location-schema"
import { locationLabel, useLocations, useSaveLocation } from "@/features/locations/use-locations"
import { useWarehouseOptions } from "@/features/warehouses/use-warehouses"
import { LOCATION_TYPE_LABELS, SPECIAL_PURPOSE_LABELS } from "@/lib/inventory-labels"
import { optionsFrom } from "@/lib/catalog-labels"
import { applyApiErrors } from "@/lib/form-errors"
import { changedFields } from "@/lib/zod-helpers"
import {
  LOCATION_TYPES,
  SPECIAL_PURPOSES,
  type Location,
  type LocationType,
  type LocationUpdate,
} from "@/types/locations"

const TYPE_OPTIONS = optionsFrom(LOCATION_TYPE_LABELS, LOCATION_TYPES)
const PURPOSE_OPTIONS = optionsFrom(SPECIAL_PURPOSE_LABELS, SPECIAL_PURPOSES)

export interface LocationFormDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** Ubicación a editar (nombre, cliente dedicado y capacidades). */
  location?: Location
  /** Depósito fijo para el alta (p. ej. desde el detalle del depósito). */
  warehouseId?: string
  /** Ubicación padre propuesta para el alta. */
  parent?: Pick<Location, "id" | "location_type">
}

function toInput(
  location: Location | undefined,
  warehouseId: string | undefined,
  parent: LocationFormDialogProps["parent"]
): LocationFormInput {
  const proposedType: LocationType = parent
    ? (LOCATION_TYPES.find(
        (type) => type !== "SPECIAL" && isValidParent(type, parent.location_type)
      ) ?? "POSITION")
    : "ZONE"
  return {
    warehouse_id: location?.warehouse_id ?? warehouseId ?? "",
    parent_id: location?.parent_id ?? parent?.id ?? "",
    location_type: location?.location_type ?? proposedType,
    special_purpose: location?.special_purpose ?? "",
    code: location?.code ?? "",
    name: location?.name ?? "",
    customer_id: location?.customer_id ?? "",
    max_units: location?.max_units ?? "",
    max_weight_kg: location?.max_weight_kg ?? "",
    max_volume_m3: location?.max_volume_m3 ?? "",
  }
}

function LocationForm({
  location,
  warehouseId,
  parent,
  onDone,
}: Omit<LocationFormDialogProps, "open" | "onOpenChange"> & { onDone: () => void }) {
  const editing = location !== undefined
  const scope = useCustomerScope()
  const [formError, setFormError] = useState<string | null>(null)
  const schema = useMemo(() => locationSchema({ creating: !editing }), [editing])
  const form = useForm<LocationFormInput, unknown, LocationFormValues>({
    resolver: zodResolver(schema),
    defaultValues: toInput(location, warehouseId, parent),
  })
  const [chosenWarehouse, locationType] = useWatch({
    control: form.control,
    name: ["warehouse_id", "location_type"],
  })
  const warehouses = useWarehouseOptions({ enabled: !editing && !warehouseId, onlyActive: true })
  const candidates = useLocations(
    { page: 1, page_size: 100, warehouse_id: chosenWarehouse, is_active: true },
    { enabled: !editing && chosenWarehouse !== "" }
  )
  const customers = useCustomerOptions({ enabled: scope.canChooseCustomer, onlyActive: true })
  const save = useSaveLocation()

  const parentOptions = (candidates.data?.items ?? [])
    .filter(
      (item) =>
        canHaveChildren(item.location_type) && isValidParent(locationType, item.location_type)
    )
    .map((item) => ({
      value: item.id,
      label: `${locationLabel(item)} (${LOCATION_TYPE_LABELS[item.location_type]})`,
    }))

  // El propósito especial solo aplica a ubicaciones especiales.
  useEffect(() => {
    if (locationType !== "SPECIAL") form.setValue("special_purpose", "")
  }, [form, locationType])

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    // Jerarquía: el padre elegido debe admitir el tipo (el backend lo vuelve a validar).
    const parentType = candidates.data?.items.find((item) => item.id === values.parent_id)
    const problem =
      !editing && parentType ? hierarchyError(values.location_type, parentType.location_type) : null
    if (problem) {
      form.setError("parent_id", { type: "validate", message: problem }, { shouldFocus: true })
      return
    }
    try {
      if (location) {
        const editable: LocationUpdate = {
          name: values.name,
          max_units: values.max_units,
          max_weight_kg: values.max_weight_kg,
          max_volume_m3: values.max_volume_m3,
        }
        if (scope.canChooseCustomer) editable.customer_id = values.customer_id
        const body = changedFields(location, editable)
        if (Object.keys(body).length > 0) await save.mutateAsync({ id: location.id, body })
      } else {
        await save.mutateAsync({
          body: {
            warehouse_id: values.warehouse_id,
            parent_id: values.parent_id,
            location_type: values.location_type,
            special_purpose: values.special_purpose,
            code: values.code,
            name: values.name,
            customer_id: scope.canChooseCustomer ? values.customer_id : null,
            max_units: values.max_units,
            max_weight_kg: values.max_weight_kg,
            max_volume_m3: values.max_volume_m3,
          },
        })
      }
      onDone()
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: LOCATION_FIELDS,
          codeFields: LOCATION_CODE_FIELDS,
        })
      )
    }
  })

  return (
    <Form {...form}>
      <form noValidate onSubmit={onSubmit} className="flex flex-col gap-4" aria-label="Ubicación">
        <FormErrorAlert message={formError} />
        {editing ? (
          <p className="text-sm">
            <span className="text-muted-foreground">Ubicación: </span>
            <span className="font-mono">{location.full_code}</span> ·{" "}
            {LOCATION_TYPE_LABELS[location.location_type]}
            {location.special_purpose && ` (${SPECIAL_PURPOSE_LABELS[location.special_purpose]})`}
          </p>
        ) : (
          <div className="grid gap-4 sm:grid-cols-2">
            {warehouseId ? (
              <FieldMessage control={form.control} name="warehouse_id" />
            ) : (
              <SelectField
                control={form.control}
                name="warehouse_id"
                label="Depósito"
                required
                className="sm:col-span-2"
                placeholder={warehouses.isLoading ? "Cargando depósitos…" : "Elegí un depósito"}
                options={warehouses.options}
              />
            )}
            <SelectField
              control={form.control}
              name="location_type"
              label="Tipo"
              required
              options={TYPE_OPTIONS}
              description={
                isStorableType(locationType)
                  ? "Admite existencias."
                  : "Agrupa ubicaciones: no admite existencias."
              }
            />
            {locationType === "SPECIAL" ? (
              <SelectField
                control={form.control}
                name="special_purpose"
                label="Propósito especial"
                required
                placeholder="Elegí el propósito"
                options={PURPOSE_OPTIONS}
              />
            ) : (
              <div className="hidden sm:block" aria-hidden="true" />
            )}
            <SelectField
              control={form.control}
              name="parent_id"
              label="Ubicación padre"
              disabled={chosenWarehouse === ""}
              placeholder={
                candidates.isLoading ? "Cargando ubicaciones…" : "Ninguna (del depósito)"
              }
              options={parentOptions}
              description={
                locationType === "SPECIAL"
                  ? "Del depósito o de un sector."
                  : "Debe ser de un nivel superior al tipo elegido."
              }
            />
            <TextField
              control={form.control}
              name="code"
              label="Código"
              required
              autoComplete="off"
              inputClassName="font-mono uppercase"
              description="Único entre las ubicaciones hermanas."
            />
          </div>
        )}
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField control={form.control} name="name" label="Nombre" />
          {scope.canChooseCustomer && (
            <SelectField
              control={form.control}
              name="customer_id"
              label="Cliente dedicado"
              placeholder={customers.isLoading ? "Cargando clientes…" : "Sin cliente dedicado"}
              options={customers.options}
              description="Si se elige, solo admite mercadería de ese cliente."
            />
          )}
        </div>
        <Separator />
        <p className="text-sm font-medium">Capacidad máxima (opcional)</p>
        <div className="grid gap-4 sm:grid-cols-3">
          <TextField control={form.control} name="max_units" label="Unidades" inputMode="decimal" />
          <TextField
            control={form.control}
            name="max_weight_kg"
            label="Peso (kg)"
            inputMode="decimal"
          />
          <TextField
            control={form.control}
            name="max_volume_m3"
            label="Volumen (m³)"
            inputMode="decimal"
          />
        </div>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDone} disabled={save.isPending}>
            Cancelar
          </Button>
          <Button type="submit" disabled={save.isPending}>
            {save.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            {editing ? "Guardar cambios" : "Crear ubicación"}
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

/** Alta y edición de ubicaciones. */
export function LocationFormDialog({
  open,
  onOpenChange,
  location,
  warehouseId,
  parent,
}: LocationFormDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{location ? "Editar ubicación" : "Nueva ubicación"}</DialogTitle>
          <DialogDescription>
            {location
              ? `${location.warehouse_code} · ${location.full_code}`
              : "Sectores, pasillos, estanterías, niveles, posiciones y ubicaciones especiales."}
          </DialogDescription>
        </DialogHeader>
        {open && (
          <LocationForm
            location={location}
            warehouseId={warehouseId}
            parent={parent}
            onDone={() => onOpenChange(false)}
          />
        )}
      </DialogContent>
    </Dialog>
  )
}
