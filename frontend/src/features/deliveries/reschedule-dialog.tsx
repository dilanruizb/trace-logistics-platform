import { zodResolver } from "@hookform/resolvers/zod"
import { LoaderCircle } from "lucide-react"
import { useState } from "react"
import { useForm } from "react-hook-form"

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
import { todayIso } from "@/features/deliveries/delivery-rules"
import {
  rescheduleSchema,
  type RescheduleInput,
  type RescheduleValues,
} from "@/features/deliveries/delivery-schema"
import { useReschedule } from "@/features/deliveries/use-deliveries"
import { applyApiErrors } from "@/lib/form-errors"

function RescheduleForm({ shipmentId, onDone }: { shipmentId: string; onDone: () => void }) {
  const [formError, setFormError] = useState<string | null>(null)
  const reschedule = useReschedule(shipmentId)
  const form = useForm<RescheduleInput, unknown, RescheduleValues>({
    resolver: zodResolver(rescheduleSchema),
    defaultValues: { scheduled_for: "", reason: "" },
  })
  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    try {
      await reschedule.mutateAsync(values)
      onDone()
    } catch (error) {
      setFormError(applyApiErrors(error, form.setError, { fields: ["scheduled_for", "reason"] }))
    }
  })
  return (
    <Form {...form}>
      <form
        noValidate
        onSubmit={onSubmit}
        className="flex flex-col gap-4"
        aria-label="Reprogramar entrega"
      >
        <FormErrorAlert message={formError} title="No se pudo reprogramar" />
        <TextField
          control={form.control}
          name="scheduled_for"
          label="Nueva fecha de entrega"
          type="date"
          required
          inputClassName="min-h-11"
          description={`Desde hoy (${todayIso()}) en adelante.`}
        />
        <TextareaField control={form.control} name="reason" label="Motivo" rows={2} />
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDone} disabled={reschedule.isPending}>
            Cancelar
          </Button>
          <Button type="submit" disabled={reschedule.isPending}>
            {reschedule.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            Reprogramar
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

/** Reprogramación de una entrega fallida o parcial: vuelve a En reparto. */
export function RescheduleDialog({
  shipmentId,
  shipmentNumber,
  open,
  onOpenChange,
}: {
  shipmentId: string
  shipmentNumber: string
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && (
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Reprogramar {shipmentNumber}</DialogTitle>
            <DialogDescription>
              El envío vuelve a En reparto para un nuevo intento con lo que sigue pendiente.
            </DialogDescription>
          </DialogHeader>
          <RescheduleForm shipmentId={shipmentId} onDone={() => onOpenChange(false)} />
        </DialogContent>
      )}
    </Dialog>
  )
}
