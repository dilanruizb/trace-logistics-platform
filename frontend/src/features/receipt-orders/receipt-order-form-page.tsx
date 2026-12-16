import { zodResolver } from "@hookform/resolvers/zod"
import { ArrowLeft, LoaderCircle, Plus, Trash2 } from "lucide-react"
import { useEffect, useMemo, useState } from "react"
import { useFieldArray, useForm, useWatch } from "react-hook-form"
import { Link, useNavigate } from "react-router"

import {
  FieldMessage,
  FormErrorAlert,
  SelectField,
  TextField,
  TextareaField,
} from "@/components/form-fields"
import { PageHeader } from "@/components/page-header"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form"
import { useCustomerOptions, useCustomerScope } from "@/features/customers/use-customers"
import { ProductPicker } from "@/features/products/product-picker"
import {
  RECEIPT_ORDER_CODE_FIELDS,
  RECEIPT_ORDER_FIELDS,
  receiptOrderSchema,
  type ReceiptOrderFormInput,
  type ReceiptOrderFormValues,
} from "@/features/receipt-orders/receipt-order-schema"
import { useCreateReceiptOrder } from "@/features/receipt-orders/use-receipt-orders"
import { useWarehouseOptions } from "@/features/warehouses/use-warehouses"
import { UNIT_LABELS } from "@/lib/catalog-labels"
import { applyApiErrors } from "@/lib/form-errors"
import type { Product } from "@/types/products"

type LineInput = ReceiptOrderFormInput["lines"][number]

function emptyLine(): LineInput {
  return {
    product_id: "",
    product_label: "",
    unit_of_measure: "",
    tracking_type: "",
    expected_quantity: "",
    notes: "",
  }
}

/** Alta de una orden de recepción con sus líneas (productos activos del cliente). */
export function ReceiptOrderFormPage() {
  const navigate = useNavigate()
  const scope = useCustomerScope()
  const [formError, setFormError] = useState<string | null>(null)
  // Productos elegidos por línea (el selector necesita el objeto completo).
  const [picked, setPicked] = useState<Record<string, Product | null>>({})
  const schema = useMemo(() => receiptOrderSchema(!scope.isExternal), [scope.isExternal])
  const form = useForm<ReceiptOrderFormInput, unknown, ReceiptOrderFormValues>({
    resolver: zodResolver(schema),
    defaultValues: {
      customer_id: scope.ownCustomer?.id ?? "",
      warehouse_id: "",
      supplier_name: "",
      supplier_reference: "",
      expected_date: "",
      notes: "",
      lines: [emptyLine()],
    },
  })
  const lines = useFieldArray({ control: form.control, name: "lines" })
  const customerId = useWatch({ control: form.control, name: "customer_id" })
  const customers = useCustomerOptions({ enabled: scope.canChooseCustomer, onlyActive: true })
  const warehouses = useWarehouseOptions({ onlyActive: true })
  const create = useCreateReceiptOrder()

  // Cambiar el cliente invalida los productos elegidos (son de cada cliente).
  useEffect(() => {
    if (scope.isExternal) return
    form.setValue("lines", [emptyLine()])
  }, [form, customerId, scope.isExternal])

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    try {
      const order = await create.mutateAsync({
        ...(scope.isExternal ? {} : { customer_id: values.customer_id }),
        warehouse_id: values.warehouse_id,
        supplier_name: values.supplier_name,
        supplier_reference: values.supplier_reference,
        expected_date: values.expected_date,
        notes: values.notes,
        lines: values.lines.map((line) => ({
          product_id: line.product_id,
          expected_quantity: line.expected_quantity,
          notes: line.notes,
        })),
      })
      void navigate(`/ordenes-recepcion/${order.id}`)
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: RECEIPT_ORDER_FIELDS,
          codeFields: RECEIPT_ORDER_CODE_FIELDS,
        })
      )
    }
  })

  const customerChosen = scope.isExternal || customerId !== ""

  return (
    <div className="flex flex-col gap-6">
      <Button variant="ghost" size="sm" asChild className="w-fit">
        <Link to="/ordenes-recepcion">
          <ArrowLeft aria-hidden="true" />
          Órdenes de recepción
        </Link>
      </Button>
      <PageHeader
        title="Nueva orden de recepción"
        description="Mercadería que se espera recibir de un proveedor para un cliente."
      />
      <Form {...form}>
        <form
          noValidate
          onSubmit={onSubmit}
          className="flex flex-col gap-6"
          aria-label="Orden de recepción"
        >
          <FormErrorAlert message={formError} />
          <Card className="gap-4">
            <CardHeader>
              <CardTitle className="text-base">Datos de la orden</CardTitle>
            </CardHeader>
            <CardContent className="grid gap-4 sm:grid-cols-2">
              {scope.canChooseCustomer ? (
                <SelectField
                  control={form.control}
                  name="customer_id"
                  label="Cliente"
                  required
                  placeholder={customers.isLoading ? "Cargando clientes…" : "Elegí un cliente"}
                  options={customers.options}
                />
              ) : (
                <div className="flex flex-col gap-2">
                  <span className="text-sm font-medium">Cliente</span>
                  <span className="text-sm text-muted-foreground">
                    {scope.ownCustomer?.business_name ??
                      "Tu usuario no puede elegir el cliente de la orden."}
                  </span>
                  <FieldMessage control={form.control} name="customer_id" />
                </div>
              )}
              <SelectField
                control={form.control}
                name="warehouse_id"
                label="Depósito"
                required
                placeholder={warehouses.isLoading ? "Cargando depósitos…" : "Elegí un depósito"}
                options={warehouses.options}
              />
              <TextField control={form.control} name="supplier_name" label="Proveedor" required />
              <TextField
                control={form.control}
                name="supplier_reference"
                label="Referencia del proveedor"
                description="Remito, factura u orden de compra."
              />
              <TextField
                control={form.control}
                name="expected_date"
                label="Fecha esperada"
                type="date"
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
            <CardHeader className="flex flex-row items-center justify-between gap-3">
              <CardTitle className="text-base">Productos esperados</CardTitle>
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={!customerChosen}
                onClick={() => lines.append(emptyLine())}
              >
                <Plus aria-hidden="true" />
                Agregar producto
              </Button>
            </CardHeader>
            <CardContent className="flex flex-col gap-4">
              {!customerChosen && (
                <p className="text-sm text-muted-foreground">
                  Elegí el cliente para ver sus productos activos.
                </p>
              )}
              <FieldMessage control={form.control} name="lines" />
              {lines.fields.map((line, index) => {
                const product = picked[line.id] ?? null
                return (
                  <fieldset
                    key={line.id}
                    className="grid gap-4 rounded-md border p-4 sm:grid-cols-[minmax(0,2fr)_minmax(0,1fr)_auto]"
                  >
                    <legend className="px-1 text-sm font-medium">Línea {index + 1}</legend>
                    <FormField
                      control={form.control}
                      name={`lines.${index}.product_id`}
                      render={({ field }) => (
                        <FormItem>
                          <FormLabel className="after:-ml-1 after:text-destructive after:content-['*']">
                            Producto
                          </FormLabel>
                          <FormControl>
                            <ProductPicker
                              value={product}
                              customerId={scope.isExternal ? undefined : customerId}
                              disabled={!customerChosen}
                              searchLabel={`Buscar producto de la línea ${index + 1}`}
                              onChange={(next) => {
                                setPicked((current) => ({ ...current, [line.id]: next }))
                                field.onChange(next?.id ?? "")
                                form.setValue(
                                  `lines.${index}.product_label`,
                                  next ? `${next.sku} — ${next.name}` : ""
                                )
                                form.setValue(
                                  `lines.${index}.unit_of_measure`,
                                  next?.unit_of_measure ?? ""
                                )
                                form.setValue(
                                  `lines.${index}.tracking_type`,
                                  next?.tracking_type ?? ""
                                )
                              }}
                            />
                          </FormControl>
                          <FormMessage />
                        </FormItem>
                      )}
                    />
                    <TextField
                      control={form.control}
                      name={`lines.${index}.expected_quantity`}
                      label="Cantidad esperada"
                      required
                      inputMode="decimal"
                      description={
                        product
                          ? `${UNIT_LABELS[product.unit_of_measure] ?? product.unit_of_measure}`
                          : undefined
                      }
                    />
                    <div className="flex items-start sm:pt-6">
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon-sm"
                        aria-label={`Quitar línea ${index + 1}`}
                        disabled={lines.fields.length === 1}
                        onClick={() => lines.remove(index)}
                      >
                        <Trash2 aria-hidden="true" />
                      </Button>
                    </div>
                    <TextField
                      control={form.control}
                      name={`lines.${index}.notes`}
                      label="Observaciones de la línea"
                      className="sm:col-span-3"
                    />
                  </fieldset>
                )
              })}
            </CardContent>
          </Card>

          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" asChild>
              <Link to="/ordenes-recepcion">Cancelar</Link>
            </Button>
            <Button type="submit" disabled={create.isPending}>
              {create.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
              Crear orden
            </Button>
          </div>
        </form>
      </Form>
    </div>
  )
}
