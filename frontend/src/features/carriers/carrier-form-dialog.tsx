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
import {
  CARRIER_CODE_FIELDS,
  CARRIER_FIELDS,
  carrierSchema,
  type CarrierFormInput,
  type CarrierFormValues,
} from "@/features/carriers/carrier-schema"
import { useSaveCarrier } from "@/features/carriers/use-carriers"
import { optionsFrom } from "@/lib/catalog-labels"
import { applyApiErrors } from "@/lib/form-errors"
import { INTEGRATION_LABELS } from "@/lib/shipment-labels"
import { changedFields } from "@/lib/zod-helpers"
import { INTEGRATION_TYPES, type Carrier, type CarrierUpdate } from "@/types/shipments"

const INTEGRATION_OPTIONS = optionsFrom(INTEGRATION_LABELS, INTEGRATION_TYPES)

function toInput(carrier: Carrier | undefined): CarrierFormInput {
  return {
    code: carrier?.code ?? "",
    name: carrier?.name ?? "",
    trade_name: carrier?.trade_name ?? "",
    tax_id: carrier?.tax_id ?? "",
    email: carrier?.email ?? "",
    phone: carrier?.phone ?? "",
    address: carrier?.address ?? "",
    city: carrier?.city ?? "",
    province: carrier?.province ?? "",
    country_code: carrier?.country_code ?? "AR",
    website: carrier?.website ?? "",
    notes: carrier?.notes ?? "",
    integration_type: carrier?.integration_type ?? "MANUAL",
    tracking_url_template: carrier?.tracking_url_template ?? "",
  }
}

function CarrierForm({
  carrier,
  onDone,
  onSaved,
}: {
  carrier?: Carrier
  onDone: () => void
  onSaved?: (carrier: Carrier) => void
}) {
  const editing = carrier !== undefined
  const [formError, setFormError] = useState<string | null>(null)
  const schema = useMemo(() => carrierSchema(!editing), [editing])
  const form = useForm<CarrierFormInput, unknown, CarrierFormValues>({
    resolver: zodResolver(schema),
    defaultValues: toInput(carrier),
  })
  const save = useSaveCarrier()

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    const { code, ...rest } = values
    try {
      let saved: Carrier
      if (carrier) {
        const body: CarrierUpdate = changedFields(carrier, rest)
        saved =
          Object.keys(body).length > 0
            ? ((await save.mutateAsync({ id: carrier.id, body })) as Carrier)
            : carrier
      } else {
        saved = (await save.mutateAsync({ body: { code, ...rest } })) as Carrier
      }
      onDone()
      onSaved?.(saved)
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: CARRIER_FIELDS,
          codeFields: CARRIER_CODE_FIELDS,
        })
      )
    }
  })

  return (
    <Form {...form}>
      <form
        noValidate
        onSubmit={onSubmit}
        className="flex flex-col gap-4"
        aria-label="Transportista"
      >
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
            label="Razón social"
            required
            autoFocus={editing}
          />
          <TextField control={form.control} name="trade_name" label="Nombre comercial" />
          <TextField control={form.control} name="tax_id" label="CUIT / identificación fiscal" />
          <TextField control={form.control} name="email" label="Email" type="email" />
          <TextField control={form.control} name="phone" label="Teléfono" />
          <TextField
            control={form.control}
            name="address"
            label="Dirección"
            className="sm:col-span-2"
          />
          <TextField control={form.control} name="city" label="Localidad" />
          <TextField control={form.control} name="province" label="Provincia" />
          <TextField
            control={form.control}
            name="country_code"
            label="País"
            required
            maxLength={2}
            inputClassName="font-mono uppercase"
          />
          <TextField control={form.control} name="website" label="Sitio web" />
          <SelectField
            control={form.control}
            name="integration_type"
            label="Integración"
            required
            options={INTEGRATION_OPTIONS}
            description="Manual: los eventos se cargan a mano. API: recibe actualizaciones del transportista."
          />
          <TextField
            control={form.control}
            name="tracking_url_template"
            label="Plantilla de URL de seguimiento"
            placeholder="https://transportista.com/seguimiento?codigo={tracking}"
            description="Usá {tracking} donde va el código de seguimiento."
          />
        </div>
        <TextareaField control={form.control} name="notes" label="Observaciones" rows={2} />
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDone} disabled={save.isPending}>
            Cancelar
          </Button>
          <Button type="submit" disabled={save.isPending}>
            {save.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            {editing ? "Guardar cambios" : "Crear transportista"}
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

/** Alta y edición de transportistas. */
export function CarrierFormDialog({
  open,
  onOpenChange,
  carrier,
  onSaved,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  carrier?: Carrier
  onSaved?: (carrier: Carrier) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{carrier ? "Editar transportista" : "Nuevo transportista"}</DialogTitle>
          <DialogDescription>
            {carrier
              ? `${carrier.code} · ${carrier.name}`
              : "Los transportistas llevan los envíos desde el depósito hasta el destino."}
          </DialogDescription>
        </DialogHeader>
        {open && (
          <CarrierForm carrier={carrier} onDone={() => onOpenChange(false)} onSaved={onSaved} />
        )}
      </DialogContent>
    </Dialog>
  )
}
