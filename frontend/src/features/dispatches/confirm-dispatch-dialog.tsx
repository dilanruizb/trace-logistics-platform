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
import {
  confirmDispatchSchema,
  toIso,
  type ConfirmDispatchInput,
  type ConfirmDispatchValues,
} from "@/features/dispatches/dispatch-schema"
import { useConfirmDispatch } from "@/features/dispatches/use-dispatches"
import { applyApiErrors } from "@/lib/form-errors"
import { formatWeight } from "@/lib/shipment-labels"
import type { Dispatch } from "@/types/shipments"

function ConfirmForm({ dispatch, onDone }: { dispatch: Dispatch; onDone: () => void }) {
  const [formError, setFormError] = useState<string | null>(null)
  const confirm = useConfirmDispatch(dispatch.id)
  const form = useForm<ConfirmDispatchInput, unknown, ConfirmDispatchValues>({
    resolver: zodResolver(confirmDispatchSchema),
    defaultValues: { dispatched_at: "", notes: "" },
  })
  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    try {
      await confirm.mutateAsync({ dispatched_at: toIso(values.dispatched_at), notes: values.notes })
      onDone()
    } catch (error) {
      setFormError(applyApiErrors(error, form.setError, { fields: ["dispatched_at", "notes"] }))
    }
  })
  return (
    <Form {...form}>
      <form
        noValidate
        onSubmit={onSubmit}
        className="flex flex-col gap-4"
        aria-label="Confirmar despacho"
      >
        <FormErrorAlert message={formError} title="No se pudo confirmar el despacho" />
        <TextField
          control={form.control}
          name="dispatched_at"
          label="Fecha y hora de salida"
          type="datetime-local"
          description="Si la dejás vacía se usa el momento actual. No puede ser futura."
        />
        <TextareaField control={form.control} name="notes" label="Observaciones" rows={2} />
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDone} disabled={confirm.isPending}>
            Cancelar
          </Button>
          <Button type="submit" disabled={confirm.isPending}>
            {confirm.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            Confirmar despacho
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

/** Confirma la salida: los envíos pasan a Despachado y su mercadería sale del inventario. */
export function ConfirmDispatchDialog({
  dispatch,
  open,
  onOpenChange,
}: {
  dispatch: Dispatch
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && (
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>¿Confirmar {dispatch.number}?</DialogTitle>
            <DialogDescription>
              {dispatch.shipments.length === 1 ? "1 envío" : `${dispatch.shipments.length} envíos`},{" "}
              {dispatch.total_packages} paquetes, {formatWeight(dispatch.total_weight_kg)}. La
              mercadería sale del inventario del depósito y queda en tránsito hacia el destino. No
              se puede deshacer.
            </DialogDescription>
          </DialogHeader>
          <ConfirmForm dispatch={dispatch} onDone={() => onOpenChange(false)} />
        </DialogContent>
      )}
    </Dialog>
  )
}
