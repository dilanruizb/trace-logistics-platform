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
  RECEIPT_ORDER_HEADER_FIELDS,
  receiptOrderHeaderSchema,
  type ReceiptOrderHeaderInput,
  type ReceiptOrderHeaderValues,
} from "@/features/receipt-orders/receipt-order-schema"
import { useUpdateReceiptOrder } from "@/features/receipt-orders/use-receipt-orders"
import { applyApiErrors } from "@/lib/form-errors"
import { changedFields } from "@/lib/zod-helpers"
import type { ReceiptOrder } from "@/types/receipts"

function HeaderForm({ order, onDone }: { order: ReceiptOrder; onDone: () => void }) {
  const [formError, setFormError] = useState<string | null>(null)
  const form = useForm<ReceiptOrderHeaderInput, unknown, ReceiptOrderHeaderValues>({
    resolver: zodResolver(receiptOrderHeaderSchema),
    defaultValues: {
      supplier_name: order.supplier_name,
      supplier_reference: order.supplier_reference ?? "",
      expected_date: order.expected_date ?? "",
      notes: order.notes ?? "",
    },
  })
  const update = useUpdateReceiptOrder(order.id)

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    try {
      const body = changedFields(order, values)
      if (Object.keys(body).length > 0) await update.mutateAsync(body)
      onDone()
    } catch (error) {
      setFormError(applyApiErrors(error, form.setError, { fields: RECEIPT_ORDER_HEADER_FIELDS }))
    }
  })

  return (
    <Form {...form}>
      <form noValidate onSubmit={onSubmit} className="flex flex-col gap-4" aria-label="Cabecera">
        <FormErrorAlert message={formError} />
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField control={form.control} name="supplier_name" label="Proveedor" required />
          <TextField
            control={form.control}
            name="supplier_reference"
            label="Referencia del proveedor"
          />
          <TextField
            control={form.control}
            name="expected_date"
            label="Fecha esperada"
            type="date"
          />
        </div>
        <TextareaField control={form.control} name="notes" label="Observaciones" rows={2} />
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDone} disabled={update.isPending}>
            Cancelar
          </Button>
          <Button type="submit" disabled={update.isPending}>
            {update.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            Guardar cambios
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

/** Edición de la cabecera de una orden abierta sin recepciones. */
export function ReceiptOrderHeaderDialog({
  order,
  open,
  onOpenChange,
}: {
  order: ReceiptOrder
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>Editar orden {order.number}</DialogTitle>
          <DialogDescription>
            Solo se modifican los datos de cabecera mientras la orden no tenga recepciones.
          </DialogDescription>
        </DialogHeader>
        {open && <HeaderForm order={order} onDone={() => onOpenChange(false)} />}
      </DialogContent>
    </Dialog>
  )
}
