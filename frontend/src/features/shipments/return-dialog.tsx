import { zodResolver } from "@hookform/resolvers/zod"
import { LoaderCircle } from "lucide-react"
import { useState } from "react"
import { useForm } from "react-hook-form"
import { z } from "zod"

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
import { locationLabel, useLocations } from "@/features/locations/use-locations"
import { useReturnShipment } from "@/features/shipments/use-shipments"
import { applyApiErrors } from "@/lib/form-errors"
import { optionalText, requiredText } from "@/lib/zod-helpers"
import type { Shipment } from "@/types/shipments"

const schema = z.object({
  location_id: z.string().min(1, "Elegí la ubicación de devoluciones."),
  reason: requiredText(500, "Ingresá el motivo de la devolución."),
  notes: optionalText(1000),
})
type Input = z.input<typeof schema>
type Values = z.output<typeof schema>

function ReturnForm({ shipment, onDone }: { shipment: Shipment; onDone: () => void }) {
  const [formError, setFormError] = useState<string | null>(null)
  const returned = useReturnShipment(shipment.id)
  const locations = useLocations({
    page: 1,
    page_size: 100,
    warehouse_id: shipment.warehouse_id,
    special_purpose: "RETURNS",
    is_active: true,
  })
  const options = (locations.data?.items ?? [])
    .filter((location) => location.is_active && !location.inbound_blocked)
    .map((location) => ({ value: location.id, label: locationLabel(location) }))
  const form = useForm<Input, unknown, Values>({
    resolver: zodResolver(schema),
    defaultValues: { location_id: "", reason: "", notes: "" },
  })
  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    try {
      await returned.mutateAsync(values)
      onDone()
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: ["location_id", "reason", "notes"],
          codeFields: { location_inbound_blocked: "location_id" },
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
        aria-label="Devolver envío"
      >
        <FormErrorAlert message={formError} title="No se pudo registrar la devolución" />
        <SelectField
          control={form.control}
          name="location_id"
          label="Ubicación de devoluciones"
          required
          placeholder={
            locations.isPending
              ? "Cargando ubicaciones…"
              : options.length === 0
                ? "El depósito no tiene ubicación de devoluciones"
                : "Elegí la ubicación"
          }
          options={options}
          description="La mercadería vuelve en estado En inspección: nunca queda disponible directamente."
        />
        <TextField control={form.control} name="reason" label="Motivo" required maxLength={500} />
        <TextareaField control={form.control} name="notes" label="Observaciones" rows={2} />
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDone} disabled={returned.isPending}>
            Cancelar
          </Button>
          <Button type="submit" variant="destructive" disabled={returned.isPending}>
            {returned.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            Registrar devolución
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

/** Devolución de un envío despachado a la ubicación RETURNS del depósito de origen. */
export function ReturnDialog({
  shipment,
  open,
  onOpenChange,
}: {
  shipment: Shipment
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && (
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>¿Devolver {shipment.number}?</DialogTitle>
            <DialogDescription>
              El envío pasa a Devuelto y su mercadería ingresa al depósito {shipment.warehouse_code}
              .
            </DialogDescription>
          </DialogHeader>
          <ReturnForm shipment={shipment} onDone={() => onOpenChange(false)} />
        </DialogContent>
      )}
    </Dialog>
  )
}
