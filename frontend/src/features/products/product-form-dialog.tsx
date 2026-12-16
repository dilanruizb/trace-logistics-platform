import { zodResolver } from "@hookform/resolvers/zod"
import { LoaderCircle } from "lucide-react"
import { useEffect, useMemo, useState } from "react"
import { useForm, useWatch } from "react-hook-form"

import {
  CheckboxField,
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
import { Form } from "@/components/ui/form"
import { Separator } from "@/components/ui/separator"
import { useCategoryOptions } from "@/features/categories/use-categories"
import { useCustomerOptions, useCustomerScope } from "@/features/customers/use-customers"
import {
  computeVolume,
  PRODUCT_CODE_FIELDS,
  PRODUCT_FIELDS,
  productSchema,
  type ProductFormInput,
  type ProductFormValues,
} from "@/features/products/product-schema"
import { useSaveProduct } from "@/features/products/use-products"
import { optionsFrom, TRACKING_LABELS, UNIT_LABELS } from "@/lib/catalog-labels"
import { applyApiErrors } from "@/lib/form-errors"
import { changedFields } from "@/lib/zod-helpers"
import {
  TRACKING_TYPES,
  UNITS_OF_MEASURE,
  type Product,
  type ProductCreate,
} from "@/types/products"

const UNIT_OPTIONS = optionsFrom(UNIT_LABELS, UNITS_OF_MEASURE).map((option) => ({
  ...option,
  label: `${option.label} (${option.value})`,
}))
const TRACKING_OPTIONS = optionsFrom(TRACKING_LABELS, TRACKING_TYPES)

interface ProductFormDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  product?: Product
  onSaved?: (product: Product) => void
}

function toInput(product: Product | undefined, ownCustomerId: string): ProductFormInput {
  return {
    customer_id: product?.customer_id ?? ownCustomerId,
    sku: product?.sku ?? "",
    name: product?.name ?? "",
    description: product?.description ?? "",
    brand: product?.brand ?? "",
    model: product?.model ?? "",
    category_id: product?.category_id ?? "",
    internal_code: product?.internal_code ?? "",
    unit_of_measure: product?.unit_of_measure ?? "UNIT",
    weight_kg: product?.weight_kg ?? "",
    length_cm: product?.length_cm ?? "",
    width_cm: product?.width_cm ?? "",
    height_cm: product?.height_cm ?? "",
    volume_m3: product?.volume_m3 ?? "",
    tracking_type: product?.tracking_type ?? "NONE",
    requires_expiration: product?.requires_expiration ?? false,
  }
}

function ProductForm({
  product,
  onDone,
  onSaved,
}: {
  product?: Product
  onDone: () => void
  onSaved?: (product: Product) => void
}) {
  const editing = product !== undefined
  const scope = useCustomerScope()
  const [formError, setFormError] = useState<string | null>(null)
  const schema = useMemo(
    () => productSchema(!editing && !scope.isExternal),
    [editing, scope.isExternal]
  )
  const form = useForm<ProductFormInput, unknown, ProductFormValues>({
    resolver: zodResolver(schema),
    defaultValues: toInput(product, scope.ownCustomer?.id ?? ""),
  })
  const [customerId, trackingType, length, width, height] = useWatch({
    control: form.control,
    name: ["customer_id", "tracking_type", "length_cm", "width_cm", "height_cm"],
  })
  const customers = useCustomerOptions({
    enabled: !editing && scope.canChooseCustomer,
    onlyActive: true,
  })
  const categories = useCategoryOptions({
    customerId,
    enabled: customerId !== "",
    onlyActive: !editing,
  })
  const save = useSaveProduct()
  const volume = computeVolume(length, width, height)
  const trackingLocked = editing && (product.lots_count > 0 || product.serials_count > 0)

  // El vencimiento obligatorio solo aplica a productos con seguimiento por lote.
  useEffect(() => {
    if (trackingType !== "LOT") form.setValue("requires_expiration", false)
  }, [form, trackingType])

  // Cambiar el cliente invalida la categoría elegida (puede ser de otro cliente).
  useEffect(() => {
    if (!editing) form.setValue("category_id", "")
  }, [editing, form, customerId])

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    const { customer_id: chosenCustomer, sku, ...rest } = values
    // Con largo, ancho y alto el backend calcula el volumen y no acepta otro valor.
    const editable: Omit<ProductCreate, "customer_id" | "sku"> = { ...rest }
    if (volume !== null) delete editable.volume_m3
    try {
      let saved: Product
      if (product) {
        const body = changedFields(product, editable)
        saved =
          Object.keys(body).length > 0 ? await save.mutateAsync({ id: product.id, body }) : product
      } else {
        const body: ProductCreate = { sku, ...editable }
        if (!scope.isExternal) body.customer_id = chosenCustomer
        saved = await save.mutateAsync({ body })
      }
      onDone()
      onSaved?.(saved)
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: PRODUCT_FIELDS,
          codeFields: PRODUCT_CODE_FIELDS,
        })
      )
    }
  })

  const customerName = product?.customer_name ?? scope.ownCustomer?.business_name

  return (
    <Form {...form}>
      <form noValidate onSubmit={onSubmit} className="flex flex-col gap-4" aria-label="Producto">
        <FormErrorAlert message={formError} />

        <div className="grid gap-4 sm:grid-cols-2">
          {editing || !scope.canChooseCustomer ? (
            <div className="flex flex-col gap-2 sm:col-span-2">
              <span className="text-sm font-medium">Cliente propietario</span>
              <span className="text-sm text-muted-foreground">
                {customerName ?? "Tu usuario no puede elegir el cliente propietario."}
                {editing && " · Solo se cambia con una transferencia de propietario."}
              </span>
              <FieldMessage control={form.control} name="customer_id" />
            </div>
          ) : (
            <SelectField
              control={form.control}
              name="customer_id"
              label="Cliente propietario"
              required
              className="sm:col-span-2"
              placeholder={customers.isLoading ? "Cargando clientes…" : "Elegí un cliente"}
              options={customers.options}
            />
          )}
          <TextField
            control={form.control}
            name="sku"
            label="SKU"
            required={!editing}
            disabled={editing}
            readOnly={editing}
            autoFocus={!editing}
            inputClassName="font-mono"
            description={editing ? "El SKU no se puede modificar." : "Único por cliente."}
          />
          <TextField
            control={form.control}
            name="name"
            label="Nombre"
            required
            autoFocus={editing}
          />
          <TextField control={form.control} name="brand" label="Marca" />
          <TextField control={form.control} name="model" label="Modelo" />
          <TextField
            control={form.control}
            name="internal_code"
            label="Código interno"
            inputClassName="font-mono"
          />
          <SelectField
            control={form.control}
            name="category_id"
            label="Categoría"
            disabled={customerId === ""}
            placeholder={categories.isLoading ? "Cargando categorías…" : "Sin categoría"}
            options={categories.options}
          />
          <SelectField
            control={form.control}
            name="unit_of_measure"
            label="Unidad de medida"
            required
            options={UNIT_OPTIONS}
          />
        </div>
        <TextareaField control={form.control} name="description" label="Descripción" rows={2} />

        <Separator />
        <p className="text-sm font-medium">Peso y dimensiones</p>
        <div className="grid gap-4 sm:grid-cols-3">
          <TextField
            control={form.control}
            name="weight_kg"
            label="Peso (kg)"
            inputMode="decimal"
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
          {volume !== null ? (
            <div className="flex flex-col gap-2 sm:col-span-2">
              <span className="text-sm font-medium">Volumen (m³)</span>
              <output
                className="flex h-9 items-center rounded-md border bg-muted/40 px-3 text-sm"
                aria-label="Volumen calculado"
              >
                {volume.toLocaleString("es-AR", { maximumFractionDigits: 6 })}
              </output>
              <span className="text-xs text-muted-foreground">
                Calculado a partir de largo × ancho × alto.
              </span>
            </div>
          ) : (
            <TextField
              control={form.control}
              name="volume_m3"
              label="Volumen (m³)"
              inputMode="decimal"
              className="sm:col-span-2"
              description="Si cargás largo, ancho y alto se calcula automáticamente."
            />
          )}
        </div>

        <Separator />
        <div className="grid gap-4 sm:grid-cols-2">
          <SelectField
            control={form.control}
            name="tracking_type"
            label="Seguimiento"
            required
            disabled={trackingLocked}
            options={TRACKING_OPTIONS}
            description={
              trackingLocked
                ? "No se puede cambiar: el producto ya tiene lotes o series."
                : "Define si el producto se controla por lote o por número de serie."
            }
          />
          <CheckboxField
            control={form.control}
            name="requires_expiration"
            label="Requiere fecha de vencimiento"
            disabled={trackingType !== "LOT"}
            description="Solo para productos con seguimiento por lote."
            className="sm:pt-7"
          />
        </div>

        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDone} disabled={save.isPending}>
            Cancelar
          </Button>
          <Button type="submit" disabled={save.isPending}>
            {save.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            {editing ? "Guardar cambios" : "Crear producto"}
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

/** Alta y edición de productos. */
export function ProductFormDialog({
  open,
  onOpenChange,
  product,
  onSaved,
}: ProductFormDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle>{product ? "Editar producto" : "Nuevo producto"}</DialogTitle>
          <DialogDescription>
            {product ? `${product.sku} · ${product.name}` : "Todo producto pertenece a un cliente."}
          </DialogDescription>
        </DialogHeader>
        {open && (
          <ProductForm product={product} onDone={() => onOpenChange(false)} onSaved={onSaved} />
        )}
      </DialogContent>
    </Dialog>
  )
}
