import { zodResolver } from "@hookform/resolvers/zod"
import { LoaderCircle, Plus, Trash2 } from "lucide-react"
import { useState } from "react"
import { useFieldArray, useForm, useWatch, type Control, type UseFormReturn } from "react-hook-form"

import { FormErrorAlert, SelectField, TextField } from "@/components/form-fields"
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
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { useLots } from "@/features/lots/use-lots"
import { useSerials } from "@/features/serials/use-serials"
import {
  PACKAGE_CODE_FIELDS,
  PACKAGE_FIELDS,
  packageSchema,
  toPackageBody,
  type PackageFormInput,
  type PackageFormValues,
} from "@/features/shipments/package-schema"
import { packableByLine } from "@/features/shipments/shipment-rules"
import { useSavePackage, useShipments } from "@/features/shipments/use-shipments"
import { useOrder } from "@/features/orders/use-orders"
import { applyApiErrors } from "@/lib/form-errors"
import { PACKAGE_TYPE_LABELS } from "@/lib/shipment-labels"
import { optionsFrom } from "@/lib/catalog-labels"
import { formatQuantity, requiresIntegerQuantity } from "@/lib/quantity"
import type { Order, OrderLine } from "@/types/orders"
import { PACKAGE_TYPES, type Shipment, type ShipmentPackage } from "@/types/shipments"

const TYPE_OPTIONS = optionsFrom(PACKAGE_TYPE_LABELS, PACKAGE_TYPES)

type Item = PackageFormInput["items"][number]

function emptyItem(line?: OrderLine, packable: number | null = null): Item {
  return {
    order_line_id: line?.id ?? "",
    lot_id: "",
    serial_id: "",
    quantity: "",
    tracking_type: line?.tracking_type ?? "NONE",
    integer: line ? requiresIntegerQuantity(line.unit_of_measure, line.tracking_type) : false,
    packable,
  }
}

function toInput(
  pack: ShipmentPackage | undefined,
  lines: readonly OrderLine[],
  packable: Record<string, number>
): PackageFormInput {
  return {
    package_type: pack?.package_type ?? "BOX",
    weight_kg: pack?.weight_kg ?? "",
    length_cm: pack?.length_cm ?? "",
    width_cm: pack?.width_cm ?? "",
    height_cm: pack?.height_cm ?? "",
    label: pack?.label ?? "",
    items: pack
      ? pack.items.map((item) => {
          const line = lines.find((l) => l.id === item.order_line_id)
          return {
            ...emptyItem(line, packable[item.order_line_id] ?? null),
            lot_id: item.lot_id ?? "",
            serial_id: item.serial_id ?? "",
            quantity: item.quantity,
          }
        })
      : [emptyItem()],
  }
}

function ItemRow({
  index,
  control,
  form,
  lines,
  packable,
  customerId,
  canRemove,
  onRemove,
}: {
  index: number
  control: Control<PackageFormInput, unknown, PackageFormValues>
  form: UseFormReturn<PackageFormInput, unknown, PackageFormValues>
  lines: readonly OrderLine[]
  packable: Record<string, number>
  customerId: string
  canRemove: boolean
  onRemove: () => void
}) {
  const lineId = useWatch({ control, name: `items.${index}.order_line_id` })
  const line = lines.find((l) => l.id === lineId)
  const lots = useLots(
    { page: 1, page_size: 100, product_id: line?.product_id, customer_id: customerId },
    { enabled: line?.tracking_type === "LOT" }
  )
  const serials = useSerials(
    { page: 1, page_size: 100, product_id: line?.product_id, customer_id: customerId },
    { enabled: line?.tracking_type === "SERIAL" }
  )
  const free = line ? (packable[line.id] ?? 0) : null

  return (
    <li
      aria-label={`Ítem ${index + 1}`}
      className="flex flex-col gap-3 rounded-lg border p-3"
      data-testid={`package-item-${index}`}
    >
      <div className="grid gap-3 sm:grid-cols-2">
        <FormField
          control={control}
          name={`items.${index}.order_line_id`}
          render={({ field }) => (
            <FormItem className="sm:col-span-2">
              <FormLabel>Línea del pedido</FormLabel>
              <FormControl>
                <NativeSelect
                  {...field}
                  onChange={(event) => {
                    const next = lines.find((l) => l.id === event.target.value)
                    field.onChange(event.target.value)
                    form.setValue(`items.${index}.tracking_type`, next?.tracking_type ?? "NONE")
                    form.setValue(
                      `items.${index}.integer`,
                      next
                        ? requiresIntegerQuantity(next.unit_of_measure, next.tracking_type)
                        : false
                    )
                    form.setValue(`items.${index}.packable`, next ? (packable[next.id] ?? 0) : null)
                    form.setValue(`items.${index}.lot_id`, "")
                    form.setValue(`items.${index}.serial_id`, "")
                    if (next?.tracking_type === "SERIAL")
                      form.setValue(`items.${index}.quantity`, "1")
                  }}
                >
                  <NativeSelectOption value="">Elegí la línea</NativeSelectOption>
                  {lines.map((l) => (
                    <NativeSelectOption key={l.id} value={l.id}>
                      {l.product_sku} — {l.product_name} (empacable{" "}
                      {formatQuantity(String(packable[l.id] ?? 0))})
                    </NativeSelectOption>
                  ))}
                </NativeSelect>
              </FormControl>
              <FormMessage />
            </FormItem>
          )}
        />
        {line?.tracking_type === "LOT" && (
          <SelectField
            control={control}
            name={`items.${index}.lot_id`}
            label="Lote"
            required
            placeholder={lots.isPending ? "Cargando lotes…" : "Elegí el lote"}
            options={(lots.data?.items ?? []).map((lot) => ({
              value: lot.id,
              label: lot.lot_code,
            }))}
          />
        )}
        {line?.tracking_type === "SERIAL" && (
          <SelectField
            control={control}
            name={`items.${index}.serial_id`}
            label="Serie"
            required
            placeholder={serials.isPending ? "Cargando series…" : "Elegí la serie"}
            options={(serials.data?.items ?? []).map((serial) => ({
              value: serial.id,
              label: serial.serial_number,
            }))}
          />
        )}
        <TextField
          control={control}
          name={`items.${index}.quantity`}
          label="Cantidad"
          required
          inputMode="decimal"
          autoComplete="off"
          readOnly={line?.tracking_type === "SERIAL"}
          description={
            free !== null ? `Se puede empacar hasta ${formatQuantity(String(free))}.` : undefined
          }
        />
      </div>
      {canRemove && (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="w-fit"
          onClick={onRemove}
          aria-label={`Quitar ítem ${index + 1}`}
        >
          <Trash2 aria-hidden="true" />
          Quitar ítem
        </Button>
      )}
    </li>
  )
}

function PackageForm({
  shipment,
  order,
  pack,
  onDone,
}: {
  shipment: Shipment
  order: Order
  pack?: ShipmentPackage
  onDone: () => void
}) {
  const [formError, setFormError] = useState<string | null>(null)
  const save = useSavePackage(shipment.id)
  const others = useShipments({ order_id: order.id, page: 1, page_size: 100 })
  const otherShipments = (others.data?.items ?? []).filter(
    (s) => s.id !== shipment.id && s.status !== "CANCELLED"
  )
  const currentPackages = shipment.packages.filter((p) => p.id !== pack?.id)
  const lines = order.lines
  const packable = packableByLine(lines, otherShipments, currentPackages)
  const packableLines = lines.filter(
    (line) => (packable[line.id] ?? 0) > 0 || pack?.items.some((i) => i.order_line_id === line.id)
  )

  const form = useForm<PackageFormInput, unknown, PackageFormValues>({
    resolver: zodResolver(packageSchema),
    defaultValues: toInput(pack, lines, packable),
  })
  const items = useFieldArray({ control: form.control, name: "items" })

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    try {
      await save.mutateAsync({ packageId: pack?.id, body: toPackageBody(values) })
      onDone()
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: PACKAGE_FIELDS,
          codeFields: PACKAGE_CODE_FIELDS,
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
        aria-label={pack ? "Editar paquete" : "Nuevo paquete"}
      >
        <FormErrorAlert message={formError} />
        <div className="grid gap-4 sm:grid-cols-2">
          <SelectField
            control={form.control}
            name="package_type"
            label="Tipo de paquete"
            required
            options={TYPE_OPTIONS}
          />
          <TextField
            control={form.control}
            name="weight_kg"
            label="Peso (kg)"
            required
            inputMode="decimal"
            autoComplete="off"
            description={
              shipment.carrier_service_name
                ? `Servicio ${shipment.carrier_service_name}: el peso máximo lo valida el backend.`
                : undefined
            }
          />
          <TextField
            control={form.control}
            name="length_cm"
            label="Largo (cm)"
            inputMode="decimal"
          />
          <TextField
            control={form.control}
            name="width_cm"
            label="Ancho (cm)"
            inputMode="decimal"
          />
          <TextField
            control={form.control}
            name="height_cm"
            label="Alto (cm)"
            inputMode="decimal"
          />
          <TextField control={form.control} name="label" label="Etiqueta" maxLength={100} />
        </div>
        <div className="flex flex-col gap-3">
          <p className="text-sm font-medium">Ítems</p>
          {form.formState.errors.items?.message && (
            <p role="alert" className="text-sm text-destructive">
              {form.formState.errors.items.message}
            </p>
          )}
          <ul className="flex flex-col gap-3" aria-label="Ítems del paquete">
            {items.fields.map((field, index) => (
              <ItemRow
                key={field.id}
                index={index}
                control={form.control}
                form={form}
                lines={packableLines}
                packable={packable}
                customerId={order.customer_id}
                canRemove={items.fields.length > 1}
                onRemove={() => items.remove(index)}
              />
            ))}
          </ul>
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="w-fit"
            onClick={() => items.append(emptyItem())}
          >
            <Plus aria-hidden="true" />
            Agregar ítem
          </Button>
        </div>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDone} disabled={save.isPending}>
            Cancelar
          </Button>
          <Button type="submit" disabled={save.isPending}>
            {save.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            {pack ? "Guardar paquete" : "Agregar paquete"}
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

/** Alta y edición de un paquete del envío (solo con el envío pendiente de despacho). */
export function PackageFormDialog({
  shipment,
  pack,
  open,
  onOpenChange,
}: {
  shipment: Shipment
  /** Paquete a editar; sin él, alta. */
  pack?: ShipmentPackage
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const order = useOrder(shipment.order_id)
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && (
        <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>{pack ? `Editar ${pack.number}` : "Nuevo paquete"}</DialogTitle>
            <DialogDescription>
              Envío {shipment.number} · Pedido {shipment.order_number}. Cada ítem sale de una línea
              del pedido, con su lote o serie.
            </DialogDescription>
          </DialogHeader>
          {order.isPending ? (
            <p role="status" className="text-sm text-muted-foreground">
              Cargando el pedido…
            </p>
          ) : order.isError ? (
            <FormErrorAlert message="No se pudo cargar el pedido del envío." title="Error" />
          ) : (
            <PackageForm
              key={pack?.id ?? "new"}
              shipment={shipment}
              order={order.data}
              pack={pack}
              onDone={() => onOpenChange(false)}
            />
          )}
        </DialogContent>
      )}
    </Dialog>
  )
}
