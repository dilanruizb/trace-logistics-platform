import { zodResolver } from "@hookform/resolvers/zod"
import { useQueries } from "@tanstack/react-query"
import { ArrowLeft, LoaderCircle, PackagePlus, Trash2, TriangleAlert } from "lucide-react"
import { useEffect, useMemo, useState } from "react"
import { useFieldArray, useForm, useWatch, type Control, type Path } from "react-hook-form"
import { Link, useNavigate, useParams } from "react-router"

import { QueryError } from "@/components/data-states"
import {
  FieldMessage,
  FormErrorAlert,
  SelectField,
  TextField,
  TextareaField,
} from "@/components/form-fields"
import { ReceiptOrderStatusBadge } from "@/components/inventory-badges"
import { ToneBadge } from "@/components/status-badge"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Form } from "@/components/ui/form"
import { Label } from "@/components/ui/label"
import { Skeleton } from "@/components/ui/skeleton"
import { useLocationOptions } from "@/features/locations/use-locations"
import { ProductPicker } from "@/features/products/product-picker"
import { productsKeys } from "@/features/products/use-products"
import { isReceivable } from "@/features/receipt-orders/receipt-order-status"
import { useCreateReceipt, useReceiptOrder } from "@/features/receipt-orders/use-receipt-orders"
import {
  parseSerials,
  RECEIPT_CODE_FIELDS,
  RECEIPT_FIELDS,
  receiptLineAliases,
  receiptSchema,
  toReceiptPayload,
  type ReceiptFormInput,
  type ReceiptFormValues,
  type ReceiptProductInfo,
} from "@/features/receipts/receipt-schema"
import { useIdempotencyKey } from "@/features/receipts/use-idempotency-key"
import { useWarehouse } from "@/features/warehouses/use-warehouses"
import { TRACKING_LABELS, UNIT_LABELS } from "@/lib/catalog-labels"
import { applyApiErrors } from "@/lib/form-errors"
import { formatQuantity } from "@/lib/quantity"
import { getProduct } from "@/services/products"
import type { Product } from "@/types/products"
import type { ReceiptOrder } from "@/types/receipts"

type LineInput = ReceiptFormInput["lines"][number]

function orderLines(order: ReceiptOrder): LineInput[] {
  return order.lines.map((line) => ({
    order_line_id: line.id,
    product_id: line.product_id,
    product_label: `${line.product_sku} — ${line.product_name}`,
    tracking_type: line.tracking_type,
    quantity: "",
    damaged_quantity: "",
    lot_code: "",
    manufactured_on: "",
    expires_on: "",
    serial_numbers: "",
    location_id: "",
    notes: "",
  }))
}

function SerialCounter({
  control,
  index,
}: {
  control: Control<ReceiptFormInput, unknown, ReceiptFormValues>
  index: number
}) {
  const [quantity, damaged, serials] = useWatch({
    control,
    name: [
      `lines.${index}.quantity`,
      `lines.${index}.damaged_quantity`,
      `lines.${index}.serial_numbers`,
    ],
  })
  const units =
    (Number((quantity ?? "").replace(",", ".")) || 0) +
    (Number((damaged ?? "").replace(",", ".")) || 0)
  return (
    <>
      Una por renglón: primero las buenas y al final las dañadas. Cargadas{" "}
      {parseSerials(serials ?? "").length} de {units.toLocaleString("es-AR")}.
    </>
  )
}

function ReceiptForm({ order }: { order: ReceiptOrder }) {
  const navigate = useNavigate()
  const [formError, setFormError] = useState<string | null>(null)
  // Productos no esperados elegidos (por id de producto).
  const [extraProducts, setExtraProducts] = useState<Record<string, Product>>({})
  const [picking, setPicking] = useState<Product | null>(null)

  // Unidad de medida y vencimiento obligatorio de los productos de la orden.
  const productIds = useMemo(
    () => [...new Set(order.lines.map((line) => line.product_id))],
    [order.lines]
  )
  const productQueries = useQueries({
    queries: productIds.map((id) => ({
      queryKey: productsKeys.detail(id),
      queryFn: ({ signal }: { signal: AbortSignal }) => getProduct(id, { signal }),
    })),
  })
  const productInfo = useMemo(() => {
    const info: Record<string, ReceiptProductInfo> = {}
    for (const query of productQueries) {
      if (query.data) info[query.data.id] = query.data
    }
    for (const product of Object.values(extraProducts)) info[product.id] = product
    return info
  }, [productQueries, extraProducts])

  const schema = useMemo(() => receiptSchema(productInfo), [productInfo])
  const form = useForm<ReceiptFormInput, unknown, ReceiptFormValues>({
    resolver: zodResolver(schema),
    defaultValues: {
      location_id: "",
      received_at: "",
      notes: "",
      lines: orderLines(order),
    },
  })
  const lines = useFieldArray({ control: form.control, name: "lines" })
  const warehouse = useWarehouse(order.warehouse_id)
  const locations = useLocationOptions({
    warehouseId: order.warehouse_id,
    storableOnly: true,
    onlyOperable: true,
  })
  const create = useCreateReceipt(order.id)
  const idempotency = useIdempotencyKey()

  // Propone la ubicación de recepción por defecto del depósito.
  const defaultLocation = warehouse.data?.settings.default_receiving_location_id ?? null
  useEffect(() => {
    if (defaultLocation && form.getValues("location_id") === "") {
      form.setValue("location_id", defaultLocation)
    }
  }, [form, defaultLocation])

  const addUnexpected = () => {
    if (!picking) return
    setExtraProducts((current) => ({ ...current, [picking.id]: picking }))
    lines.append({
      order_line_id: "",
      product_id: picking.id,
      product_label: `${picking.sku} — ${picking.name}`,
      tracking_type: picking.tracking_type,
      quantity: "",
      damaged_quantity: "",
      lot_code: "",
      manufactured_on: "",
      expires_on: "",
      serial_numbers: "",
      location_id: "",
      notes: "",
    })
    setPicking(null)
  }

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    const { body, formIndexes } = toReceiptPayload(values)
    // Misma clave para los reintentos del mismo envío; nueva si cambió tras un rechazo 4xx.
    const idempotencyKey = idempotency.keyFor({ orderId: order.id, body })
    try {
      // Un 200 con `Idempotent-Replayed: true` trae la recepción original: también es éxito.
      const receipt = await create.mutateAsync({ body, idempotencyKey })
      void navigate(`/recepciones/${receipt.id}`)
    } catch (error) {
      idempotency.failed(error)
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: RECEIPT_FIELDS,
          codeFields: RECEIPT_CODE_FIELDS,
          fieldAliases: receiptLineAliases(formIndexes) as Record<string, Path<ReceiptFormInput>>,
        })
      )
    }
  })

  const linesByOrderLine = new Map(order.lines.map((line) => [line.id, line]))

  return (
    <Form {...form}>
      <form
        noValidate
        onSubmit={onSubmit}
        className="flex flex-col gap-6"
        aria-label="Registrar recepción"
      >
        <FormErrorAlert message={formError} title="No se pudo registrar la recepción" />
        <Card className="gap-4">
          <CardHeader>
            <CardTitle className="text-base">Datos de la recepción</CardTitle>
          </CardHeader>
          <CardContent className="grid gap-4 sm:grid-cols-2">
            <SelectField
              control={form.control}
              name="location_id"
              label="Ubicación de recepción"
              required
              placeholder={locations.isLoading ? "Cargando ubicaciones…" : "Elegí la ubicación"}
              options={locations.options}
              description="Ubicación almacenable del depósito de la orden. Cada línea puede indicar otra."
            />
            <TextField
              control={form.control}
              name="received_at"
              label="Fecha y hora de recepción"
              type="datetime-local"
              description="Si se deja vacía, se usa el momento del registro."
            />
            <TextareaField
              control={form.control}
              name="notes"
              label="Observaciones"
              rows={2}
              className="sm:col-span-2"
            />
          </CardContent>
        </Card>

        <Card className="gap-4">
          <CardHeader>
            <CardTitle className="text-base">Mercadería recibida</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-col gap-4">
            <p className="text-sm text-muted-foreground">
              Lo bueno hasta completar lo esperado queda disponible; el sobrante pasa a inspección y
              lo dañado queda bloqueado, con su discrepancia. Las líneas sin cantidad no se envían.
            </p>
            <FieldMessage control={form.control} name="lines" />
            {lines.fields.map((field, index) => {
              const orderLine = linesByOrderLine.get(field.order_line_id)
              const info = productInfo[field.product_id]
              const tracking = field.tracking_type || null
              return (
                <fieldset
                  key={field.id}
                  className="flex flex-col gap-4 rounded-md border p-4"
                  aria-label={field.product_label}
                >
                  <legend className="sr-only">{field.product_label}</legend>
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="flex min-w-0 flex-col gap-1">
                      <span className="font-medium">{field.product_label}</span>
                      <span className="flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
                        {tracking && <span>{TRACKING_LABELS[tracking]}</span>}
                        {info?.unit_of_measure && (
                          <span>· {UNIT_LABELS[info.unit_of_measure]}</span>
                        )}
                        {orderLine ? (
                          <span>
                            · Esperado {formatQuantity(orderLine.expected_quantity)} · Pendiente{" "}
                            {formatQuantity(orderLine.pending_quantity)}
                          </span>
                        ) : (
                          <ToneBadge tone="warning">No esperado: queda en inspección</ToneBadge>
                        )}
                      </span>
                    </div>
                    {!orderLine && (
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon-sm"
                        aria-label={`Quitar ${field.product_label}`}
                        onClick={() => lines.remove(index)}
                      >
                        <Trash2 aria-hidden="true" />
                      </Button>
                    )}
                  </div>
                  <FieldMessage control={form.control} name={`lines.${index}.product_id`} />
                  <div className="grid gap-4 sm:grid-cols-3">
                    <TextField
                      control={form.control}
                      name={`lines.${index}.quantity`}
                      label="Cantidad buena"
                      inputMode="decimal"
                      required={!orderLine}
                    />
                    <TextField
                      control={form.control}
                      name={`lines.${index}.damaged_quantity`}
                      label="Cantidad dañada"
                      inputMode="decimal"
                    />
                    <SelectField
                      control={form.control}
                      name={`lines.${index}.location_id`}
                      label="Ubicación de la línea"
                      placeholder="La de la recepción"
                      options={locations.options}
                    />
                  </div>
                  {tracking === "LOT" && (
                    <div className="grid gap-4 sm:grid-cols-3">
                      <TextField
                        control={form.control}
                        name={`lines.${index}.lot_code`}
                        label="Lote"
                        required
                        autoComplete="off"
                        inputClassName="font-mono"
                        description="Si no existe, se crea."
                      />
                      <TextField
                        control={form.control}
                        name={`lines.${index}.manufactured_on`}
                        label="Fabricación"
                        type="date"
                      />
                      <TextField
                        control={form.control}
                        name={`lines.${index}.expires_on`}
                        label="Vencimiento"
                        type="date"
                        required={info?.requires_expiration ?? false}
                      />
                    </div>
                  )}
                  {tracking === "SERIAL" && (
                    <TextareaField
                      control={form.control}
                      name={`lines.${index}.serial_numbers`}
                      label="Números de serie"
                      required
                      rows={3}
                      description={<SerialCounter control={form.control} index={index} />}
                    />
                  )}
                  <TextField
                    control={form.control}
                    name={`lines.${index}.notes`}
                    label="Observaciones de la línea"
                  />
                </fieldset>
              )
            })}

            <div className="flex flex-col gap-2 rounded-md border border-dashed p-4">
              <Label className="text-sm font-medium">Agregar producto no esperado</Label>
              <p className="text-xs text-muted-foreground">
                Productos del cliente que llegaron sin estar en la orden: quedan en inspección con
                una discrepancia.
              </p>
              <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
                <div className="flex-1">
                  <ProductPicker
                    value={picking}
                    customerId={order.customer_id}
                    onChange={setPicking}
                    searchLabel="Buscar producto no esperado"
                    aria-label="Producto no esperado"
                  />
                </div>
                <Button type="button" variant="outline" disabled={!picking} onClick={addUnexpected}>
                  <PackagePlus aria-hidden="true" />
                  Agregar
                </Button>
              </div>
            </div>
          </CardContent>
        </Card>

        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" asChild>
            <Link to={`/ordenes-recepcion/${order.id}`}>Cancelar</Link>
          </Button>
          <Button type="submit" disabled={create.isPending}>
            {create.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            Confirmar recepción
          </Button>
        </div>
      </form>
    </Form>
  )
}

/** Registro de una recepción desde su orden: confirma la mercadería en ese momento. */
export function RegisterReceiptPage() {
  const { orderId = "" } = useParams()
  const { data: order, error, isPending, isError, isFetching, refetch } = useReceiptOrder(orderId)

  const back = (
    <Button variant="ghost" size="sm" asChild className="w-fit">
      <Link to={`/ordenes-recepcion/${orderId}`}>
        <ArrowLeft aria-hidden="true" />
        Volver a la orden
      </Link>
    </Button>
  )

  if (isPending) {
    return (
      <div className="flex flex-col gap-6">
        {back}
        <span role="status" className="sr-only">
          Cargando orden de recepción…
        </span>
        <Skeleton className="h-8 w-64" />
        <Skeleton className="h-64 w-full" />
      </div>
    )
  }
  if (isError) {
    return (
      <div className="flex flex-col gap-6">
        {back}
        <QueryError
          title="No se pudo cargar la orden de recepción."
          error={error}
          onRetry={() => void refetch()}
          retrying={isFetching}
        />
      </div>
    )
  }

  return (
    <div className="flex flex-col gap-6">
      {back}
      <div className="flex flex-col gap-1">
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-2xl font-semibold tracking-tight">
            Registrar recepción · <span className="font-mono">{order.number}</span>
          </h1>
          <ReceiptOrderStatusBadge status={order.status} />
        </div>
        <p className="text-sm text-muted-foreground">
          {order.customer_name} · {order.supplier_name} · Depósito {order.warehouse_code}
        </p>
      </div>
      {isReceivable(order) ? (
        <ReceiptForm order={order} />
      ) : (
        <Alert variant="destructive">
          <TriangleAlert aria-hidden="true" />
          <AlertTitle>La orden no admite recepciones</AlertTitle>
          <AlertDescription>
            Solo se registran recepciones en órdenes abiertas o recibidas parcialmente. Para recibir
            más mercadería, creá una nueva orden.
          </AlertDescription>
        </Alert>
      )}
    </div>
  )
}
