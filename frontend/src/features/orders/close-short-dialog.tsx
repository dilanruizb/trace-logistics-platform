import { zodResolver } from "@hookform/resolvers/zod"
import { LoaderCircle } from "lucide-react"
import { useState } from "react"
import { useForm, useWatch } from "react-hook-form"

import {
  CheckboxField,
  FieldMessage,
  FormErrorAlert,
  TextField,
  TextareaField,
} from "@/components/form-fields"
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
  closeShortDefaults,
  closeShortSchema,
  toCloseShortBody,
  type CloseShortInput,
  type CloseShortValues,
} from "@/features/orders/close-short-schema"
import { useCloseOrderShort } from "@/features/orders/use-orders"
import { applyApiErrors } from "@/lib/form-errors"
import { formatQuantity } from "@/lib/quantity"
import type { Order } from "@/types/orders"

function CloseShortForm({ order, onDone }: { order: Order; onDone: () => void }) {
  const close = useCloseOrderShort(order.id)
  const [formError, setFormError] = useState<string | null>(null)
  const form = useForm<CloseShortInput, unknown, CloseShortValues>({
    resolver: zodResolver(closeShortSchema),
    defaultValues: closeShortDefaults(order),
  })
  const all = useWatch({ control: form.control, name: "all" })
  const lines = form.getValues("lines")
  const byId = new Map(order.lines.map((line) => [line.id, line]))

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    try {
      await close.mutateAsync(toCloseShortBody(values))
      onDone()
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: ["reason", "lines", "lines.*.quantity"],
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
        aria-label="Cerrar faltantes"
      >
        <FormErrorAlert message={formError} title="No se pudo cerrar el faltante" />
        <CheckboxField
          control={form.control}
          name="all"
          label="Cerrar todo lo pendiente sin reservar"
          description="Desmarcalo para indicar la cantidad por línea."
        />
        {!all && (
          <div className="flex flex-col gap-3">
            <FieldMessage control={form.control} name="lines" />
            {lines.map((entry, index) => {
              const line = byId.get(entry.line_id)
              return (
                <TextField
                  key={entry.line_id}
                  control={form.control}
                  name={`lines.${index}.quantity`}
                  label={`${line?.product_sku ?? ""} — ${line?.product_name ?? ""}`}
                  inputMode="decimal"
                  placeholder="0"
                  description={`Pendiente sin reservar: ${formatQuantity(String(entry.max))}`}
                />
              )
            })}
          </div>
        )}
        <TextareaField control={form.control} name="reason" label="Motivo" required rows={2} />
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDone} disabled={close.isPending}>
            Cancelar
          </Button>
          <Button type="submit" variant="destructive" disabled={close.isPending}>
            {close.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            Cerrar faltante
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

/** Acepta como faltante lo pendiente sin reservar (todo o por línea). */
export function CloseShortDialog({
  order,
  open,
  onOpenChange,
}: {
  order: Order
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && (
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>Cerrar faltantes de {order.number}</DialogTitle>
            <DialogDescription>
              Lo cerrado deja de estar pendiente. No libera lo reservado ni lo ya preparado.
            </DialogDescription>
          </DialogHeader>
          <CloseShortForm order={order} onDone={() => onOpenChange(false)} />
        </DialogContent>
      )}
    </Dialog>
  )
}
