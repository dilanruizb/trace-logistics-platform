import { zodResolver } from "@hookform/resolvers/zod"
import { LoaderCircle } from "lucide-react"
import { useState } from "react"
import { useForm, useWatch } from "react-hook-form"
import { useNavigate } from "react-router"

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
import { useCarrierOptions } from "@/features/carriers/use-carriers"
import {
  DISPATCH_FIELDS,
  dispatchSchema,
  toIso,
  type DispatchFormInput,
  type DispatchFormValues,
} from "@/features/dispatches/dispatch-schema"
import { ShipmentPicker } from "@/features/dispatches/shipment-picker"
import { useCreateDispatch } from "@/features/dispatches/use-dispatches"
import { useWarehouseOptions } from "@/features/warehouses/use-warehouses"
import { applyApiErrors } from "@/lib/form-errors"

function DispatchForm({ onDone }: { onDone: () => void }) {
  const navigate = useNavigate()
  const [formError, setFormError] = useState<string | null>(null)
  const [selected, setSelected] = useState<string[]>([])
  const warehouses = useWarehouseOptions({ onlyActive: true })
  const carriers = useCarrierOptions({ onlyActive: true })
  const create = useCreateDispatch()
  const form = useForm<DispatchFormInput, unknown, DispatchFormValues>({
    resolver: zodResolver(dispatchSchema),
    defaultValues: {
      warehouse_id: "",
      carrier_id: "",
      scheduled_at: "",
      vehicle_plate: "",
      driver_name: "",
      notes: "",
    },
  })
  const warehouseId = useWatch({ control: form.control, name: "warehouse_id" })
  const carrierId = useWatch({ control: form.control, name: "carrier_id" })

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    try {
      const dispatch = await create.mutateAsync({
        warehouse_id: values.warehouse_id,
        carrier_id: values.carrier_id,
        scheduled_at: toIso(values.scheduled_at),
        vehicle_plate: values.vehicle_plate,
        driver_name: values.driver_name,
        notes: values.notes,
        shipment_ids: selected,
      })
      onDone()
      void navigate(`/despachos/${dispatch.id}`)
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: DISPATCH_FIELDS,
          codeFields: { carrier_inactive: "carrier_id" },
        })
      )
    }
  })

  // Al cambiar depósito o transportista la selección anterior deja de ser compatible.
  const resetSelection = () => setSelected([])

  return (
    <Form {...form}>
      <form
        noValidate
        onSubmit={onSubmit}
        onChange={(event) => {
          const target = event.target
          if (
            target instanceof HTMLSelectElement &&
            (target.name === "warehouse_id" || target.name === "carrier_id")
          ) {
            resetSelection()
          }
        }}
        className="flex flex-col gap-4"
        aria-label="Nuevo despacho"
      >
        <FormErrorAlert message={formError} title="No se pudo crear el despacho" />
        <div className="grid gap-4 sm:grid-cols-2">
          <SelectField
            control={form.control}
            name="warehouse_id"
            label="Depósito"
            required
            placeholder={warehouses.isLoading ? "Cargando depósitos…" : "Elegí el depósito"}
            options={warehouses.options}
          />
          <SelectField
            control={form.control}
            name="carrier_id"
            label="Transportista"
            required
            placeholder={carriers.isLoading ? "Cargando transportistas…" : "Elegí el transportista"}
            options={carriers.options}
          />
          <TextField
            control={form.control}
            name="scheduled_at"
            label="Salida programada"
            type="datetime-local"
          />
          <TextField control={form.control} name="vehicle_plate" label="Patente del vehículo" />
          <TextField
            control={form.control}
            name="driver_name"
            label="Conductor"
            className="sm:col-span-2"
          />
        </div>
        <div className="flex flex-col gap-2">
          <p className="text-sm font-medium">Envíos a despachar</p>
          <ShipmentPicker
            warehouseId={warehouseId}
            carrierId={carrierId}
            selected={selected}
            onChange={setSelected}
          />
          <p className="text-xs text-muted-foreground">
            Opcional: también podés agregar envíos después de crear el despacho.
          </p>
        </div>
        <TextareaField control={form.control} name="notes" label="Observaciones" rows={2} />
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDone} disabled={create.isPending}>
            Cancelar
          </Button>
          <Button type="submit" disabled={create.isPending}>
            {create.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            Crear despacho
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

export function DispatchFormDialog({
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
            <DialogTitle>Nuevo despacho</DialogTitle>
            <DialogDescription>
              Un despacho agrupa envíos preparados del mismo depósito y transportista. Se confirma
              cuando la mercadería sale del depósito.
            </DialogDescription>
          </DialogHeader>
          <DispatchForm onDone={() => onOpenChange(false)} />
        </DialogContent>
      )}
    </Dialog>
  )
}
