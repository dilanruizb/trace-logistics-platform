import { zodResolver } from "@hookform/resolvers/zod"
import { LoaderCircle } from "lucide-react"
import { useEffect, useMemo, useState } from "react"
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
import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form"
import { useCustomerOptions, useCustomerScope } from "@/features/customers/use-customers"
import { useLots } from "@/features/lots/use-lots"
import { ProductPicker } from "@/features/products/product-picker"
import {
  RESERVATION_CODE_FIELDS,
  RESERVATION_FIELDS,
  reservationSchema,
  type ReservationFormInput,
  type ReservationFormValues,
} from "@/features/reservations/reservation-schema"
import { useCreateReservation } from "@/features/reservations/use-reservations"
import { useWarehouseOptions } from "@/features/warehouses/use-warehouses"
import { formatPlainDate, UNIT_LABELS } from "@/lib/catalog-labels"
import { applyApiErrors } from "@/lib/form-errors"
import type { Product } from "@/types/products"
import type { Reservation } from "@/types/reservations"

function ReservationForm({
  onDone,
  onSaved,
}: {
  onDone: () => void
  onSaved?: (reservation: Reservation) => void
}) {
  const scope = useCustomerScope()
  const [formError, setFormError] = useState<string | null>(null)
  // Producto elegido, asociado al cliente con el que se eligió.
  const [picked, setPicked] = useState<{ customerId: string; product: Product | null }>({
    customerId: "",
    product: null,
  })
  const schema = useMemo(() => reservationSchema(!scope.isExternal), [scope.isExternal])
  const form = useForm<ReservationFormInput, unknown, ReservationFormValues>({
    resolver: zodResolver(schema),
    defaultValues: {
      customer_id: "",
      product_id: "",
      unit_of_measure: "",
      tracking_type: "",
      warehouse_id: "",
      quantity: "",
      lot_id: "",
      reference_type: "manual",
      reference_id: "",
      notes: "",
    },
  })
  const customerId = useWatch({ control: form.control, name: "customer_id" })
  const product = picked.customerId === customerId ? picked.product : null
  const customers = useCustomerOptions({ enabled: scope.canChooseCustomer, onlyActive: true })
  const warehouses = useWarehouseOptions({ onlyActive: true })
  const lots = useLots(
    { page: 1, page_size: 100, product_id: product?.id, status: "ACTIVE", expired: false },
    { enabled: product?.tracking_type === "LOT" }
  )
  const create = useCreateReservation()

  // Cambiar el cliente invalida el producto elegido.
  useEffect(() => {
    form.setValue("product_id", "")
    form.setValue("lot_id", "")
  }, [form, customerId])

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    try {
      const reservation = await create.mutateAsync({
        ...(scope.isExternal ? {} : { customer_id: values.customer_id }),
        product_id: values.product_id,
        warehouse_id: values.warehouse_id,
        quantity: values.quantity,
        lot_id: values.lot_id,
        reference_type: values.reference_type,
        reference_id: values.reference_id,
        notes: values.notes,
      })
      onDone()
      onSaved?.(reservation)
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: RESERVATION_FIELDS,
          codeFields: RESERVATION_CODE_FIELDS,
        })
      )
    }
  })

  return (
    <Form {...form}>
      <form noValidate onSubmit={onSubmit} className="flex flex-col gap-4" aria-label="Reserva">
        <FormErrorAlert message={formError} title="No se pudo reservar" />
        <div className="grid gap-4 sm:grid-cols-2">
          <SelectField
            control={form.control}
            name="customer_id"
            label="Cliente"
            required
            placeholder={customers.isLoading ? "Cargando clientes…" : "Elegí un cliente"}
            options={customers.options}
          />
          <SelectField
            control={form.control}
            name="warehouse_id"
            label="Depósito"
            required
            placeholder={warehouses.isLoading ? "Cargando depósitos…" : "Elegí un depósito"}
            options={warehouses.options}
          />
          <FormField
            control={form.control}
            name="product_id"
            render={({ field }) => (
              <FormItem className="sm:col-span-2">
                <FormLabel className="after:-ml-1 after:text-destructive after:content-['*']">
                  Producto
                </FormLabel>
                <FormControl>
                  <ProductPicker
                    value={product}
                    customerId={customerId || undefined}
                    disabled={customerId === ""}
                    onChange={(next) => {
                      setPicked({ customerId, product: next })
                      field.onChange(next?.id ?? "")
                      form.setValue("unit_of_measure", next?.unit_of_measure ?? "")
                      form.setValue("tracking_type", next?.tracking_type ?? "")
                      form.setValue("lot_id", "")
                    }}
                  />
                </FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
          <TextField
            control={form.control}
            name="quantity"
            label="Cantidad"
            required
            inputMode="decimal"
            description={
              product
                ? `Unidad: ${UNIT_LABELS[product.unit_of_measure] ?? product.unit_of_measure}.`
                : undefined
            }
          />
          {product?.tracking_type === "LOT" ? (
            <SelectField
              control={form.control}
              name="lot_id"
              label="Lote"
              placeholder="Cualquier lote (por vencimiento)"
              options={(lots.data?.items ?? []).map((lot) => ({
                value: lot.id,
                label: lot.expires_on
                  ? `${lot.lot_code} · vence ${formatPlainDate(lot.expires_on)}`
                  : lot.lot_code,
              }))}
            />
          ) : (
            <div className="hidden sm:block" aria-hidden="true" />
          )}
          <TextField
            control={form.control}
            name="reference_type"
            label="Tipo de referencia"
            required
            autoComplete="off"
            inputClassName="font-mono"
            description="p. ej. manual u order."
          />
          <TextField
            control={form.control}
            name="reference_id"
            label="Referencia"
            required
            autoComplete="off"
            description="Identificador del pedido o motivo (hasta 64 caracteres)."
          />
        </div>
        <TextareaField control={form.control} name="notes" label="Observaciones" rows={2} />
        <p className="text-xs text-muted-foreground">
          Se asigna existencia disponible por vencimiento más próximo (FEFO). Sin stock suficiente
          no se reserva nada.
        </p>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDone} disabled={create.isPending}>
            Cancelar
          </Button>
          <Button type="submit" disabled={create.isPending}>
            {create.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            Reservar
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

/** Alta de una reserva de existencia. */
export function ReservationFormDialog({
  open,
  onOpenChange,
  onSaved,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  onSaved?: (reservation: Reservation) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Nueva reserva</DialogTitle>
          <DialogDescription>
            Aparta existencia disponible de un producto en un depósito.
          </DialogDescription>
        </DialogHeader>
        {open && <ReservationForm onDone={() => onOpenChange(false)} onSaved={onSaved} />}
      </DialogContent>
    </Dialog>
  )
}
