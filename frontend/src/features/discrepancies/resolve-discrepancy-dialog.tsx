import { zodResolver } from "@hookform/resolvers/zod"
import { LoaderCircle } from "lucide-react"
import { useMemo, useState } from "react"
import { useForm, useWatch } from "react-hook-form"

import { FormErrorAlert, SelectField, TextareaField } from "@/components/form-fields"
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
  RESOLVE_CODE_FIELDS,
  RESOLVE_FIELDS,
  resolutionsFor,
  resolveSchema,
  type ResolveFormInput,
  type ResolveFormValues,
} from "@/features/discrepancies/discrepancy-schema"
import { useResolveDiscrepancy } from "@/features/discrepancies/use-discrepancies"
import { DISCREPANCY_RESOLUTION_LABELS, DISCREPANCY_TYPE_LABELS } from "@/lib/inventory-labels"
import { STOCK_STATUS_LABELS } from "@/lib/inventory-labels"
import { applyApiErrors } from "@/lib/form-errors"
import { formatQuantity } from "@/lib/quantity"
import type { Discrepancy, DiscrepancyResolution } from "@/types/discrepancies"

const RESOLUTION_HELP: Record<DiscrepancyResolution, string> = {
  RELEASE_TO_AVAILABLE: "La mercadería retenida pasa a disponible (cambio de estado).",
  KEEP_BLOCKED: "La mercadería queda bloqueada (si estaba en inspección pasa a bloqueada).",
  RETURN_TO_SUPPLIER: "Se egresa la mercadería retenida para devolverla al proveedor.",
  WRITE_OFF: "Se egresa la mercadería retenida como baja.",
  ACCEPT_SHORTAGE: "Se acepta el faltante. No genera movimientos de inventario.",
}

function ResolveForm({ discrepancy, onDone }: { discrepancy: Discrepancy; onDone: () => void }) {
  const [formError, setFormError] = useState<string | null>(null)
  const schema = useMemo(
    () => resolveSchema(discrepancy.discrepancy_type),
    [discrepancy.discrepancy_type]
  )
  const allowed = resolutionsFor(discrepancy.discrepancy_type)
  const form = useForm<ResolveFormInput, unknown, ResolveFormValues>({
    resolver: zodResolver(schema),
    defaultValues: { resolution: allowed.length === 1 ? allowed[0] : "", notes: "" },
  })
  const resolution = useWatch({ control: form.control, name: "resolution" })
  const resolve = useResolveDiscrepancy()

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    try {
      await resolve.mutateAsync({ id: discrepancy.id, body: values })
      onDone()
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: RESOLVE_FIELDS,
          codeFields: RESOLVE_CODE_FIELDS,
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
        aria-label="Resolver discrepancia"
      >
        <FormErrorAlert message={formError} title="No se pudo resolver" />
        <dl className="grid gap-2 text-sm sm:grid-cols-2">
          <div>
            <dt className="text-xs text-muted-foreground">Tipo</dt>
            <dd>{DISCREPANCY_TYPE_LABELS[discrepancy.discrepancy_type]}</dd>
          </div>
          <div>
            <dt className="text-xs text-muted-foreground">Cantidad</dt>
            <dd className="tabular-nums">{formatQuantity(discrepancy.quantity)}</dd>
          </div>
          <div className="sm:col-span-2">
            <dt className="text-xs text-muted-foreground">Producto</dt>
            <dd>
              <span className="font-mono">{discrepancy.product_sku}</span> ·{" "}
              {discrepancy.product_name}
              {discrepancy.lot_code && ` · Lote ${discrepancy.lot_code}`}
              {discrepancy.serial_number && ` · Serie ${discrepancy.serial_number}`}
            </dd>
          </div>
          {discrepancy.held_status && (
            <div className="sm:col-span-2">
              <dt className="text-xs text-muted-foreground">Mercadería retenida</dt>
              <dd>
                {STOCK_STATUS_LABELS[discrepancy.held_status]}
                {discrepancy.location_code && ` en ${discrepancy.location_code}`}
              </dd>
            </div>
          )}
        </dl>
        <SelectField
          control={form.control}
          name="resolution"
          label="Resolución"
          required
          placeholder={allowed.length > 1 ? "Elegí la resolución" : undefined}
          options={allowed.map((value) => ({
            value,
            label: DISCREPANCY_RESOLUTION_LABELS[value],
          }))}
          description={RESOLUTION_HELP[resolution as DiscrepancyResolution] ?? undefined}
        />
        <TextareaField
          control={form.control}
          name="notes"
          label="Observaciones"
          required
          placeholder="Entre 5 y 500 caracteres."
        />
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDone} disabled={resolve.isPending}>
            Cancelar
          </Button>
          <Button type="submit" disabled={resolve.isPending}>
            {resolve.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            Resolver
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

/** Resolución de una discrepancia con las opciones válidas para su tipo. */
export function ResolveDiscrepancyDialog({
  discrepancy,
  onClose,
}: {
  discrepancy: Discrepancy | null
  onClose: () => void
}) {
  return (
    <Dialog open={discrepancy !== null} onOpenChange={(open) => !open && onClose()}>
      {discrepancy && (
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>Resolver discrepancia {discrepancy.number}</DialogTitle>
            <DialogDescription>
              Orden {discrepancy.receipt_order_number}
              {discrepancy.receipt_number && ` · Recepción ${discrepancy.receipt_number}`}
            </DialogDescription>
          </DialogHeader>
          <ResolveForm key={discrepancy.id} discrepancy={discrepancy} onDone={onClose} />
        </DialogContent>
      )}
    </Dialog>
  )
}
