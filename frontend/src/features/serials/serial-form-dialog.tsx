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
import { useCanReleaseLots } from "@/features/lots/use-lots"
import { ProductPicker } from "@/features/products/product-picker"
import {
  SERIAL_CODE_FIELDS,
  SERIAL_FIELDS,
  serialSchema,
  type SerialFormInput,
  type SerialFormValues,
} from "@/features/serials/serial-schema"
import { isSerialHoldRelease, serialStatusTargets } from "@/features/serials/serial-status"
import { useSaveSerial } from "@/features/serials/use-serials"
import { optionsFrom, SERIAL_STATUS_LABELS } from "@/lib/catalog-labels"
import { applyApiErrors } from "@/lib/form-errors"
import { changedFields } from "@/lib/zod-helpers"
import type { Product } from "@/types/products"
import { SERIAL_STATUSES, type Serial, type SerialUpdate } from "@/types/serials"

const ALL_STATUS_OPTIONS = optionsFrom(SERIAL_STATUS_LABELS, SERIAL_STATUSES)

function SerialForm({
  serial,
  fixedProduct,
  onDone,
}: {
  serial?: Serial
  fixedProduct?: Product
  onDone: () => void
}) {
  const [formError, setFormError] = useState<string | null>(null)
  const [product, setProduct] = useState<Product | null>(fixedProduct ?? null)
  const canRelease = useCanReleaseLots()
  const schema = useMemo(() => serialSchema(!serial, serial?.status), [serial])
  // Sin `lots.release` no se ofrece reactivar una serie bloqueada.
  const statusOptions = useMemo(() => {
    if (!serial) return ALL_STATUS_OPTIONS
    const allowed = new Set([serial.status, ...serialStatusTargets(serial.status, canRelease)])
    return ALL_STATUS_OPTIONS.filter((option) => allowed.has(option.value))
  }, [serial, canRelease])
  const form = useForm<SerialFormInput, unknown, SerialFormValues>({
    resolver: zodResolver(schema),
    defaultValues: {
      product_id: serial?.product_id ?? fixedProduct?.id ?? "",
      serial_number: serial?.serial_number ?? "",
      status: serial?.status ?? "ACTIVE",
      notes: serial?.notes ?? "",
      status_reason: "",
    },
  })
  const save = useSaveSerial()
  const selectedStatus = useWatch({ control: form.control, name: "status" })
  const reactivating = serial !== undefined && isSerialHoldRelease(serial.status, selectedStatus)

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    try {
      if (serial) {
        const body: SerialUpdate = changedFields(serial, {
          status: values.status,
          notes: values.notes,
        })
        if (isSerialHoldRelease(serial.status, values.status)) {
          body.status_reason = values.status_reason
        }
        if (Object.keys(body).length > 0) await save.mutateAsync({ id: serial.id, body })
      } else {
        await save.mutateAsync({
          body: {
            product_id: values.product_id,
            serial_number: values.serial_number,
            status: values.status,
            notes: values.notes,
          },
        })
      }
      onDone()
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: SERIAL_FIELDS,
          codeFields: SERIAL_CODE_FIELDS,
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
        aria-label="Número de serie"
      >
        <FormErrorAlert message={formError} />
        {serial || fixedProduct ? (
          <div className="flex flex-col gap-2">
            <p className="text-sm">
              <span className="text-muted-foreground">Producto: </span>
              {serial
                ? `${serial.product_sku} — ${serial.product_name}`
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
                    trackingType="SERIAL"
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
            name="serial_number"
            label="Número de serie"
            required={!serial}
            disabled={serial !== undefined}
            readOnly={serial !== undefined}
            autoComplete="off"
            inputClassName="font-mono"
            description={serial ? "El número de serie no se puede modificar." : undefined}
          />
          <SelectField
            control={form.control}
            name="status"
            label="Estado"
            required
            options={statusOptions}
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
            description="Pasar a activa una serie bloqueada queda registrado en la auditoría."
          />
        )}
        <TextareaField control={form.control} name="notes" label="Observaciones" rows={2} />
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDone} disabled={save.isPending}>
            Cancelar
          </Button>
          <Button type="submit" disabled={save.isPending}>
            {save.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            {serial ? "Guardar cambios" : "Registrar número de serie"}
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

export function SerialFormDialog({
  open,
  onOpenChange,
  serial,
  product,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  serial?: Serial
  product?: Product
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>
            {serial ? `Editar número de serie ${serial.serial_number}` : "Nuevo número de serie"}
          </DialogTitle>
          <DialogDescription>
            {serial
              ? "Estado y observaciones."
              : "Solo para productos con seguimiento por número de serie."}
          </DialogDescription>
        </DialogHeader>
        {open && (
          <SerialForm serial={serial} fixedProduct={product} onDone={() => onOpenChange(false)} />
        )}
      </DialogContent>
    </Dialog>
  )
}
