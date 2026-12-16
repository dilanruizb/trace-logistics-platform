import { zodResolver } from "@hookform/resolvers/zod"
import { LoaderCircle } from "lucide-react"
import { useMemo, useState } from "react"
import { useForm, useWatch } from "react-hook-form"

import {
  FieldMessage,
  FormErrorAlert,
  SelectField,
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
import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form"
import {
  LOT_CODE_FIELDS,
  LOT_FIELDS,
  lotSchema,
  type LotFormInput,
  type LotFormValues,
} from "@/features/lots/lot-schema"
import { isLotHoldRelease, lotStatusTargets } from "@/features/lots/lot-status"
import { useCanReleaseLots, useSaveLot } from "@/features/lots/use-lots"
import { ProductPicker } from "@/features/products/product-picker"
import { LOT_STATUS_LABELS, optionsFrom } from "@/lib/catalog-labels"
import { applyApiErrors } from "@/lib/form-errors"
import { changedFields } from "@/lib/zod-helpers"
import { LOT_STATUSES, type Lot, type LotUpdate } from "@/types/lots"
import type { Product } from "@/types/products"

const ALL_STATUS_OPTIONS = optionsFrom(LOT_STATUS_LABELS, LOT_STATUSES)

interface LotFormDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** Lote a editar (estado, fechas y observaciones). */
  lot?: Lot
  /** Producto fijo para el alta (p. ej. desde el detalle del producto). */
  product?: Product
}

function LotForm({
  lot,
  fixedProduct,
  onDone,
}: {
  lot?: Lot
  fixedProduct?: Product
  onDone: () => void
}) {
  const [formError, setFormError] = useState<string | null>(null)
  const [product, setProduct] = useState<Product | null>(fixedProduct ?? null)
  const requiresExpiration = !lot && (product?.requires_expiration ?? false)
  const canRelease = useCanReleaseLots()
  const schema = useMemo(
    () => lotSchema({ creating: !lot, requiresExpiration, currentStatus: lot?.status }),
    [lot, requiresExpiration]
  )
  // Sin `lots.release` no se ofrece reactivar un lote bloqueado o en cuarentena.
  const statusOptions = useMemo(() => {
    if (!lot) return ALL_STATUS_OPTIONS
    const allowed = new Set([lot.status, ...lotStatusTargets(lot.status, canRelease)])
    return ALL_STATUS_OPTIONS.filter((option) => allowed.has(option.value))
  }, [lot, canRelease])
  const form = useForm<LotFormInput, unknown, LotFormValues>({
    resolver: zodResolver(schema),
    defaultValues: {
      product_id: lot?.product_id ?? fixedProduct?.id ?? "",
      lot_code: lot?.lot_code ?? "",
      manufactured_on: lot?.manufactured_on ?? "",
      expires_on: lot?.expires_on ?? "",
      status: lot?.status ?? "ACTIVE",
      notes: lot?.notes ?? "",
      status_reason: "",
    },
  })
  const save = useSaveLot()
  const selectedStatus = useWatch({ control: form.control, name: "status" })
  const reactivating = lot !== undefined && isLotHoldRelease(lot.status, selectedStatus)

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    const editable = {
      manufactured_on: values.manufactured_on,
      expires_on: values.expires_on,
      status: values.status,
      notes: values.notes,
    }
    try {
      if (lot) {
        const body: LotUpdate = changedFields(lot, editable)
        if (isLotHoldRelease(lot.status, values.status)) body.status_reason = values.status_reason
        if (Object.keys(body).length > 0) await save.mutateAsync({ id: lot.id, body })
      } else {
        await save.mutateAsync({
          body: { product_id: values.product_id, lot_code: values.lot_code, ...editable },
        })
      }
      onDone()
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, { fields: LOT_FIELDS, codeFields: LOT_CODE_FIELDS })
      )
    }
  })

  return (
    <Form {...form}>
      <form noValidate onSubmit={onSubmit} className="flex flex-col gap-4" aria-label="Lote">
        <FormErrorAlert message={formError} />
        {lot || fixedProduct ? (
          <div className="flex flex-col gap-2">
            <p className="text-sm">
              <span className="text-muted-foreground">Producto: </span>
              {lot
                ? `${lot.product_sku} — ${lot.product_name}`
                : `${fixedProduct?.sku} — ${fixedProduct?.name}`}
            </p>
            <FieldMessage control={form.control} name="product_id" />
          </div>
        ) : (
          <FormField
            control={form.control}
            name="product_id"
            render={({ field }) => (
              <FormItem>
                <FormLabel className="after:-ml-1 after:text-destructive after:content-['*']">
                  Producto
                </FormLabel>
                <FormControl>
                  <ProductPicker
                    value={product}
                    trackingType="LOT"
                    onChange={(next) => {
                      setProduct(next)
                      field.onChange(next?.id ?? "")
                    }}
                  />
                </FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
        )}
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField
            control={form.control}
            name="lot_code"
            label="Código de lote"
            required={!lot}
            disabled={lot !== undefined}
            readOnly={lot !== undefined}
            autoComplete="off"
            inputClassName="font-mono"
            description={lot ? "El código de lote no se puede modificar." : undefined}
          />
          <SelectField
            control={form.control}
            name="status"
            label="Estado"
            required
            options={statusOptions}
          />
          <TextField
            control={form.control}
            name="manufactured_on"
            label="Fecha de fabricación"
            type="date"
          />
          <TextField
            control={form.control}
            name="expires_on"
            label="Fecha de vencimiento"
            type="date"
            required={requiresExpiration}
            description={requiresExpiration ? "Obligatoria para este producto." : undefined}
          />
        </div>
        {reactivating && (
          <TextareaField
            control={form.control}
            name="status_reason"
            label="Motivo de la reactivación"
            required
            rows={2}
            placeholder="Entre 5 y 500 caracteres."
            description="Pasar a activo un lote bloqueado o en cuarentena queda registrado en la auditoría."
          />
        )}
        <TextareaField control={form.control} name="notes" label="Observaciones" rows={2} />
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDone} disabled={save.isPending}>
            Cancelar
          </Button>
          <Button type="submit" disabled={save.isPending}>
            {save.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            {lot ? "Guardar cambios" : "Crear lote"}
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

export function LotFormDialog({ open, onOpenChange, lot, product }: LotFormDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>{lot ? `Editar lote ${lot.lot_code}` : "Nuevo lote"}</DialogTitle>
          <DialogDescription>
            {lot
              ? "Estado, fechas y observaciones del lote."
              : "Solo para productos con seguimiento por lote."}
          </DialogDescription>
        </DialogHeader>
        {open && <LotForm lot={lot} fixedProduct={product} onDone={() => onOpenChange(false)} />}
      </DialogContent>
    </Dialog>
  )
}
