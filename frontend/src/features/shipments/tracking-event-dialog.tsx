import { zodResolver } from "@hookform/resolvers/zod"
import { LoaderCircle } from "lucide-react"
import { useState } from "react"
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
  toTrackingEventBody,
  trackingEventSchema,
  type TrackingEventInput,
  type TrackingEventValues,
} from "@/features/shipments/tracking-event-schema"
import { useCreateTrackingEvent } from "@/features/shipments/use-shipments"
import { applyApiErrors } from "@/lib/form-errors"
import { SHIPMENT_STATUS_LABELS } from "@/lib/shipment-labels"
import type { Shipment } from "@/types/shipments"

function EventForm({
  shipment,
  statuses,
  onDone,
}: {
  shipment: Shipment
  statuses: ("IN_TRANSIT" | "OUT_FOR_DELIVERY")[]
  onDone: () => void
}) {
  const [formError, setFormError] = useState<string | null>(null)
  const create = useCreateTrackingEvent(shipment.id)
  const form = useForm<TrackingEventInput, unknown, TrackingEventValues>({
    resolver: zodResolver(trackingEventSchema),
    defaultValues: { status: "", occurred_at: "", location_text: "", notes: "" },
  })
  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    try {
      await create.mutateAsync(toTrackingEventBody(values))
      onDone()
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: ["status", "occurred_at", "location_text", "notes"],
          codeFields: { invalid_shipment_transition: "status" },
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
        aria-label="Evento de seguimiento"
      >
        <FormErrorAlert message={formError} title="No se pudo registrar el evento" />
        <SelectField
          control={form.control}
          name="status"
          label="Tipo de evento"
          options={[
            { value: "", label: "Nota (sin cambio de estado)" },
            ...statuses.map((status) => ({
              value: status,
              label: `Pasa a ${SHIPMENT_STATUS_LABELS[status]}`,
            })),
          ]}
        />
        <TextField
          control={form.control}
          name="occurred_at"
          label="Fecha y hora del evento"
          type="datetime-local"
          description="Si la dejás vacía se usa el momento actual. No puede ser futura."
        />
        <TextField
          control={form.control}
          name="location_text"
          label="Ubicación declarada"
          maxLength={255}
          description="Texto libre informado por quien registra el evento: no está verificada."
        />
        <TextareaField control={form.control} name="notes" label="Notas" rows={3} />
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDone} disabled={create.isPending}>
            Cancelar
          </Button>
          <Button type="submit" disabled={create.isPending}>
            {create.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            Registrar evento
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

/** Alta de un evento de seguimiento (cambio de estado permitido o nota). */
export function TrackingEventDialog({
  shipment,
  statuses,
  open,
  onOpenChange,
}: {
  shipment: Shipment
  statuses: ("IN_TRANSIT" | "OUT_FOR_DELIVERY")[]
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && (
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>Registrar evento de {shipment.number}</DialogTitle>
            <DialogDescription>
              Los eventos quedan en el historial y no se pueden modificar.
            </DialogDescription>
          </DialogHeader>
          <EventForm shipment={shipment} statuses={statuses} onDone={() => onOpenChange(false)} />
        </DialogContent>
      )}
    </Dialog>
  )
}
