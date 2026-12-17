import { zodResolver } from "@hookform/resolvers/zod"
import { LoaderCircle } from "lucide-react"
import { useState } from "react"
import { useForm } from "react-hook-form"
import { z } from "zod"

import { FormErrorAlert, TextField } from "@/components/form-fields"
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
import { useUpdateShipment } from "@/features/shipments/use-shipments"
import { applyApiErrors } from "@/lib/form-errors"
import { optionalText } from "@/lib/zod-helpers"
import type { Shipment } from "@/types/shipments"

const schema = z.object({ external_reference: optionalText(100) })
type Input = z.input<typeof schema>
type Values = z.output<typeof schema>

function ReferenceForm({ shipment, onDone }: { shipment: Shipment; onDone: () => void }) {
  const [formError, setFormError] = useState<string | null>(null)
  const update = useUpdateShipment(shipment.id)
  const form = useForm<Input, unknown, Values>({
    resolver: zodResolver(schema),
    defaultValues: { external_reference: shipment.external_reference ?? "" },
  })
  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    try {
      await update.mutateAsync({ external_reference: values.external_reference })
      onDone()
    } catch (error) {
      setFormError(applyApiErrors(error, form.setError, { fields: ["external_reference"] }))
    }
  })
  return (
    <Form {...form}>
      <form
        noValidate
        onSubmit={onSubmit}
        className="flex flex-col gap-4"
        aria-label="Referencia externa"
      >
        <FormErrorAlert message={formError} />
        <TextField
          control={form.control}
          name="external_reference"
          label="Guía o referencia del transportista"
          autoFocus
          maxLength={100}
        />
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDone} disabled={update.isPending}>
            Cancelar
          </Button>
          <Button type="submit" disabled={update.isPending}>
            {update.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            Guardar
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

/** Edita la referencia externa (guía del transportista), editable también con el envío en curso. */
export function ReferenceDialog({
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
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Referencia externa de {shipment.number}</DialogTitle>
            <DialogDescription>
              Número de guía o remito que asigna el transportista.
            </DialogDescription>
          </DialogHeader>
          <ReferenceForm shipment={shipment} onDone={() => onOpenChange(false)} />
        </DialogContent>
      )}
    </Dialog>
  )
}
