import { zodResolver } from "@hookform/resolvers/zod"
import { LoaderCircle, MapPin } from "lucide-react"
import { useMemo, useState } from "react"
import { useForm, useWatch } from "react-hook-form"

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
  isShort,
  PICK_FIELDS,
  pickDefaults,
  pickSchema,
  toPickBody,
  type PickFormInput,
  type PickFormValues,
} from "@/features/picking/pick-schema"
import { useConfirmPickingLine } from "@/features/picking/use-picking"
import { optionsFrom, UNIT_LABELS } from "@/lib/catalog-labels"
import { applyApiErrors } from "@/lib/form-errors"
import { DIFFERENCE_REASON_LABELS } from "@/lib/order-labels"
import { formatQuantity, requiresIntegerQuantity } from "@/lib/quantity"
import { DIFFERENCE_REASONS, type PickingLine } from "@/types/picking"

const REASON_OPTIONS = optionsFrom(DIFFERENCE_REASON_LABELS, DIFFERENCE_REASONS)

function ConfirmPickForm({
  pickingId,
  line,
  onDone,
}: {
  pickingId: string
  line: PickingLine
  onDone: () => void
}) {
  const confirm = useConfirmPickingLine(pickingId)
  const [formError, setFormError] = useState<string | null>(null)
  const schema = useMemo(() => pickSchema(line), [line])
  const form = useForm<PickFormInput, unknown, PickFormValues>({
    resolver: zodResolver(schema),
    defaultValues: pickDefaults(line),
  })
  const picked = useWatch({ control: form.control, name: "picked_quantity" })
  const short = isShort(picked, line.quantity_to_pick)
  const integer = line.serial_id !== null || requiresIntegerQuantity(line.unit_of_measure, null)

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    try {
      await confirm.mutateAsync({ lineId: line.id, body: toPickBody(values, line) })
      onDone()
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: PICK_FIELDS,
          codeFields: { picking_line_already_confirmed: "picked_quantity" },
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
        aria-label="Confirmar línea"
      >
        <FormErrorAlert message={formError} title="No se pudo confirmar la línea" />
        <div className="flex flex-col gap-1 rounded-md bg-muted/50 p-3">
          <p className="flex items-center gap-2 font-mono text-lg font-semibold">
            <MapPin className="size-5 text-muted-foreground" aria-hidden="true" />
            {line.from_location_code}
          </p>
          <p className="text-sm">
            {line.product_sku} — {line.product_name}
          </p>
          {(line.lot_code || line.serial_number) && (
            <p className="font-mono text-xs text-muted-foreground">
              {line.lot_code && `Lote ${line.lot_code}`}
              {line.lot_code && line.serial_number && " · "}
              {line.serial_number && `Serie ${line.serial_number}`}
            </p>
          )}
          <p className="text-sm">
            A recoger:{" "}
            <strong className="tabular-nums">{formatQuantity(line.quantity_to_pick)}</strong>{" "}
            <span className="text-muted-foreground">{UNIT_LABELS[line.unit_of_measure]}</span>
          </p>
        </div>
        <TextField
          control={form.control}
          name="picked_quantity"
          label="Cantidad recogida"
          required
          inputMode={integer ? "numeric" : "decimal"}
          description={integer ? "Cantidad entera." : undefined}
          autoFocus
          inputClassName="h-12 text-lg tabular-nums"
        />
        {short && (
          <>
            <SelectField
              control={form.control}
              name="difference_reason"
              label="Motivo de la diferencia"
              required
              placeholder="Elegí el motivo"
              options={REASON_OPTIONS}
              description="Lo no recogido se bloquea en la ubicación hasta que un supervisor lo revise."
            />
            <TextareaField
              control={form.control}
              name="difference_notes"
              label="Notas de la diferencia"
              rows={2}
            />
          </>
        )}
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDone} disabled={confirm.isPending}>
            Cancelar
          </Button>
          <Button type="submit" disabled={confirm.isPending} className="h-11 sm:h-9">
            {confirm.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            Confirmar
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

/** Confirma lo recogido de una línea (con motivo si falta). */
export function ConfirmPickDialog({
  pickingId,
  line,
  onClose,
}: {
  pickingId: string
  line: PickingLine | null
  onClose: () => void
}) {
  return (
    <Dialog open={line !== null} onOpenChange={(open) => !open && onClose()}>
      {line && (
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Confirmar línea {line.sequence}</DialogTitle>
            <DialogDescription>
              Lo recogido pasa a la ubicación de despacho con su reserva.
            </DialogDescription>
          </DialogHeader>
          <ConfirmPickForm key={line.id} pickingId={pickingId} line={line} onDone={onClose} />
        </DialogContent>
      )}
    </Dialog>
  )
}
