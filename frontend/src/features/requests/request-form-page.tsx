import { zodResolver } from "@hookform/resolvers/zod"
import { ArrowLeft, LoaderCircle, Plus, Trash2 } from "lucide-react"
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react"
import { useFieldArray, useForm, useWatch, type Control } from "react-hook-form"
import { Link, useNavigate, useParams } from "react-router"

import { QueryError } from "@/components/data-states"
import {
  FieldMessage,
  FormErrorAlert,
  SelectField,
  TextField,
  TextareaField,
} from "@/components/form-fields"
import { PageHeader } from "@/components/page-header"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { Skeleton } from "@/components/ui/skeleton"
import { useAuth } from "@/features/auth/auth-context"
import { useCustomerOptions, useCustomerScope } from "@/features/customers/use-customers"
import { useLots } from "@/features/lots/use-lots"
import { ProductPicker } from "@/features/products/product-picker"
import { LineAvailability } from "@/features/requests/line-availability"
import {
  emptyLine,
  emptyRequestForm,
  isOutbound,
  MAX_REQUEST_LINES,
  REQUEST_CODE_FIELDS,
  REQUEST_FIELDS,
  requestSchema,
  requestToForm,
  toRequestBody,
  usesDestination,
  type RequestFormInput,
  type RequestFormValues,
} from "@/features/requests/request-schema"
import { useRequestWarehouseOptions } from "@/features/requests/use-request-warehouses"
import { useCreateRequest, useRequest, useUpdateRequest } from "@/features/requests/use-requests"
import { formatPlainDate, optionsFrom, UNIT_LABELS } from "@/lib/catalog-labels"
import { applyApiErrors } from "@/lib/form-errors"
import { PRIORITY_LABELS, REQUEST_TYPE_DESCRIPTIONS, REQUEST_TYPE_LABELS } from "@/lib/order-labels"
import type { Product } from "@/types/products"
import { PRIORITIES, REQUEST_TYPES, type OperationRequest } from "@/types/requests"

const TYPE_OPTIONS = optionsFrom(REQUEST_TYPE_LABELS, REQUEST_TYPES)
const PRIORITY_OPTIONS = optionsFrom(PRIORITY_LABELS, PRIORITIES)

type RequestControl = Control<RequestFormInput, unknown, RequestFormValues>

/** Lote opcional de una línea (lotes activos del producto). */
function LotSelect({
  control,
  index,
  productId,
}: {
  control: RequestControl
  index: number
  productId: string
}) {
  const lots = useLots(
    { product_id: productId, status: "ACTIVE", page: 1, page_size: 100 },
    { enabled: productId !== "" }
  )
  return (
    <FormField
      control={control}
      name={`lines.${index}.lot_id`}
      render={({ field }) => (
        <FormItem>
          <FormLabel>Lote</FormLabel>
          <FormControl>
            <NativeSelect {...field} value={field.value ?? ""} disabled={productId === ""}>
              <NativeSelectOption value="">
                {lots.isPending && productId !== ""
                  ? "Cargando lotes…"
                  : "Cualquier lote (por vencimiento)"}
              </NativeSelectOption>
              {(lots.data?.items ?? []).map((lot) => (
                <NativeSelectOption key={lot.id} value={lot.id}>
                  {lot.lot_code}
                  {lot.expires_on ? ` · vence ${formatPlainDate(lot.expires_on)}` : ""}
                </NativeSelectOption>
              ))}
            </NativeSelect>
          </FormControl>
          <FormMessage />
        </FormItem>
      )}
    />
  )
}

/** Disponibilidad en vivo de la línea (lee producto, lote y cantidad del formulario). */
function WatchedAvailability({
  control,
  index,
  customerId,
  warehouseId,
}: {
  control: RequestControl
  index: number
  customerId: string
  warehouseId: string
}) {
  const line = useWatch({ control, name: `lines.${index}` })
  return (
    <LineAvailability
      className="sm:col-span-3"
      customerId={customerId}
      warehouseId={warehouseId}
      productId={line?.product_id ?? ""}
      lotId={line?.lot_id || null}
      quantity={(line?.quantity ?? "").replace(",", ".")}
    />
  )
}

function RequestForm({ request }: { request?: OperationRequest }) {
  const navigate = useNavigate()
  const { hasPermission } = useAuth()
  const scope = useCustomerScope()
  const editing = request !== undefined
  const [formError, setFormError] = useState<string | null>(null)
  // Productos elegidos por línea (el selector necesita el objeto completo).
  const [picked, setPicked] = useState<Record<string, Product | null>>({})
  const schema = useMemo(
    () => requestSchema(!scope.isExternal && !editing),
    [scope.isExternal, editing]
  )
  const form = useForm<RequestFormInput, unknown, RequestFormValues>({
    resolver: zodResolver(schema),
    defaultValues: request ? requestToForm(request) : emptyRequestForm(scope.ownCustomer?.id ?? ""),
  })
  const lines = useFieldArray({ control: form.control, name: "lines" })
  const customerId = useWatch({ control: form.control, name: "customer_id" })
  const warehouseId = useWatch({ control: form.control, name: "warehouse_id" })
  const requestType = useWatch({ control: form.control, name: "request_type" })
  const customers = useCustomerOptions({
    enabled: scope.canChooseCustomer && !editing,
    onlyActive: true,
  })
  const warehouses = useRequestWarehouseOptions(
    request ? { id: request.warehouse_id, code: request.warehouse_code } : null
  )
  const create = useCreateRequest()
  const update = useUpdateRequest(request?.id ?? "")
  const pending = create.isPending || update.isPending

  // Cambiar el cliente invalida los productos elegidos (son de cada cliente).
  const previousCustomer = useRef(customerId)
  useEffect(() => {
    if (previousCustomer.current === customerId) return
    previousCustomer.current = customerId
    form.setValue("lines", [emptyLine()])
    setPicked({})
  }, [form, customerId])

  const effectiveCustomer = scope.isExternal ? (scope.ownCustomer?.id ?? "") : customerId
  const showAvailability = isOutbound(requestType) && hasPermission("orders.read")
  const customerChosen = scope.isExternal || editing || customerId !== ""

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    const body = toRequestBody(values)
    try {
      if (request) {
        // El tipo solo viaja si cambió (el cliente nunca se edita).
        const { request_type, ...rest } = body
        const saved = await update.mutateAsync(request_type === request.request_type ? rest : body)
        void navigate(`/solicitudes/${saved.id}`)
      } else {
        const saved = await create.mutateAsync({
          ...(scope.isExternal ? {} : { customer_id: values.customer_id }),
          ...body,
        })
        void navigate(`/solicitudes/${saved.id}`)
      }
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: REQUEST_FIELDS,
          codeFields: REQUEST_CODE_FIELDS,
        })
      )
    }
  })

  const backTo = request ? `/solicitudes/${request.id}` : "/solicitudes"

  return (
    <Form {...form}>
      <form noValidate onSubmit={onSubmit} className="flex flex-col gap-6" aria-label="Solicitud">
        <FormErrorAlert message={formError} />
        <Card className="gap-4">
          <CardHeader>
            <CardTitle className="text-base">Datos de la solicitud</CardTitle>
          </CardHeader>
          <CardContent className="grid gap-4 sm:grid-cols-2">
            {editing ? (
              <div className="flex flex-col gap-2">
                <span className="text-sm font-medium">Cliente</span>
                <span className="text-sm text-muted-foreground">{request.customer_name}</span>
              </div>
            ) : scope.canChooseCustomer ? (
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
                    "Tu usuario no puede elegir el cliente de la solicitud."}
                </span>
                <FieldMessage control={form.control} name="customer_id" />
              </div>
            )}
            <SelectField
              control={form.control}
              name="request_type"
              label="Tipo de solicitud"
              required
              placeholder="Elegí el tipo"
              options={TYPE_OPTIONS}
              description={requestType ? REQUEST_TYPE_DESCRIPTIONS[requestType] : undefined}
            />
            <SelectField
              control={form.control}
              name="warehouse_id"
              label="Depósito"
              required
              placeholder={
                warehouses.isLoading
                  ? "Cargando depósitos…"
                  : warehouses.options.length === 0
                    ? "No hay depósitos disponibles"
                    : "Elegí un depósito"
              }
              options={warehouses.options}
              description={warehouses.isError ? "No se pudieron cargar los depósitos." : undefined}
            />
            <SelectField
              control={form.control}
              name="priority"
              label="Prioridad"
              required
              options={PRIORITY_OPTIONS}
            />
            <TextField
              control={form.control}
              name="required_date"
              label="Fecha requerida"
              type="date"
            />
            {requestType === "INBOUND" && (
              <TextField control={form.control} name="supplier_name" label="Proveedor" required />
            )}
            <TextareaField
              control={form.control}
              name="notes"
              label="Observaciones"
              rows={2}
              className="sm:col-span-2"
            />
          </CardContent>
        </Card>

        {usesDestination(requestType) && (
          <Card className="gap-4">
            <CardHeader>
              <CardTitle className="text-base">
                {requestType === "DISPATCH" ? "Destino de la entrega" : "Datos de quien retira"}
              </CardTitle>
              {requestType === "PICKUP" && (
                <CardDescription>
                  Opcional. Si informás quién retira, el nombre es obligatorio.
                </CardDescription>
              )}
            </CardHeader>
            <CardContent className="grid gap-4 sm:grid-cols-2">
              <TextField
                control={form.control}
                name="destination.recipient_name"
                label={requestType === "DISPATCH" ? "Destinatario" : "Nombre de quien retira"}
                required={requestType === "DISPATCH"}
              />
              {requestType === "DISPATCH" && (
                <TextField
                  control={form.control}
                  name="destination.address"
                  label="Dirección"
                  required
                />
              )}
              {requestType === "DISPATCH" && (
                <>
                  <TextField control={form.control} name="destination.city" label="Localidad" />
                  <TextField control={form.control} name="destination.province" label="Provincia" />
                  <TextField
                    control={form.control}
                    name="destination.postal_code"
                    label="Código postal"
                  />
                  <TextField
                    control={form.control}
                    name="destination.country_code"
                    label="País"
                    maxLength={2}
                    description="Código de 2 letras (AR por defecto)."
                  />
                </>
              )}
              <TextField
                control={form.control}
                name="destination.phone"
                label="Teléfono"
                type="tel"
              />
              <TextField
                control={form.control}
                name="destination.email"
                label="Email"
                type="email"
              />
            </CardContent>
          </Card>
        )}

        <Card className="gap-4">
          <CardHeader className="flex flex-row items-center justify-between gap-3">
            <CardTitle className="text-base">Productos</CardTitle>
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={!customerChosen || lines.fields.length >= MAX_REQUEST_LINES}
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
            {lines.fields.map((line, index) => (
              <RequestLineFields
                key={line.id}
                control={form.control}
                index={index}
                product={picked[line.id]}
                productLabel={form.getValues(`lines.${index}.product_label`)}
                customerId={scope.isExternal ? undefined : customerId}
                disabled={!customerChosen}
                canRemove={lines.fields.length > 1}
                onRemove={() => lines.remove(index)}
                onPick={(next) => {
                  setPicked((current) => ({ ...current, [line.id]: next }))
                  form.setValue(`lines.${index}.product_id`, next?.id ?? "", {
                    shouldValidate: form.formState.isSubmitted,
                  })
                  form.setValue(
                    `lines.${index}.product_label`,
                    next ? `${next.sku} — ${next.name}` : ""
                  )
                  form.setValue(`lines.${index}.unit_of_measure`, next?.unit_of_measure ?? "")
                  form.setValue(`lines.${index}.tracking_type`, next?.tracking_type ?? "")
                  form.setValue(`lines.${index}.lot_id`, "")
                }}
                availability={
                  showAvailability ? (
                    <WatchedAvailability
                      control={form.control}
                      index={index}
                      customerId={effectiveCustomer}
                      warehouseId={warehouseId}
                    />
                  ) : null
                }
              />
            ))}
          </CardContent>
        </Card>

        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" asChild>
            <Link to={backTo}>Cancelar</Link>
          </Button>
          <Button type="submit" disabled={pending}>
            {pending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            {editing ? "Guardar cambios" : "Guardar borrador"}
          </Button>
        </div>
      </form>
    </Form>
  )
}

interface RequestLineFieldsProps {
  control: RequestControl
  index: number
  /** Producto elegido en esta sesión; `undefined` si viene de la solicitud guardada. */
  product: Product | null | undefined
  productLabel: string
  customerId?: string
  disabled: boolean
  canRemove: boolean
  onRemove: () => void
  onPick: (product: Product | null) => void
  availability: ReactNode
}

function RequestLineFields({
  control,
  index,
  product,
  productLabel,
  customerId,
  disabled,
  canRemove,
  onRemove,
  onPick,
  availability,
}: RequestLineFieldsProps) {
  const productId = useWatch({ control, name: `lines.${index}.product_id` })
  const tracking = useWatch({ control, name: `lines.${index}.tracking_type` })
  const unit = useWatch({ control, name: `lines.${index}.unit_of_measure` })
  // Línea guardada (edición): se muestra el producto y se puede cambiar.
  const [changing, setChanging] = useState(false)
  const fixed = product === undefined && productId !== "" && !changing

  return (
    <fieldset className="grid gap-4 rounded-md border p-4 sm:grid-cols-[minmax(0,2fr)_minmax(0,1fr)_auto]">
      <legend className="px-1 text-sm font-medium">Línea {index + 1}</legend>
      <FormField
        control={control}
        name={`lines.${index}.product_id`}
        render={({ field }) => (
          <FormItem>
            <FormLabel className="after:-ml-1 after:text-destructive after:content-['*']">
              Producto
            </FormLabel>
            {fixed ? (
              <div className="flex items-center justify-between gap-2 rounded-md border px-3 py-2">
                <span className="truncate text-sm">{productLabel}</span>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => {
                    setChanging(true)
                    onPick(null)
                  }}
                >
                  Cambiar
                </Button>
              </div>
            ) : (
              <FormControl>
                <ProductPicker
                  value={product ?? null}
                  customerId={customerId}
                  disabled={disabled}
                  searchLabel={`Buscar producto de la línea ${index + 1}`}
                  onChange={(next) => {
                    onPick(next)
                    field.onBlur()
                  }}
                />
              </FormControl>
            )}
            <FormMessage />
          </FormItem>
        )}
      />
      <TextField
        control={control}
        name={`lines.${index}.quantity`}
        label="Cantidad"
        required
        inputMode="decimal"
        description={unit ? UNIT_LABELS[unit] : undefined}
      />
      <div className="flex items-start sm:pt-6">
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          aria-label={`Quitar línea ${index + 1}`}
          disabled={!canRemove}
          onClick={onRemove}
        >
          <Trash2 aria-hidden="true" />
        </Button>
      </div>
      {tracking === "LOT" && (
        <div className="sm:col-span-2">
          <LotSelect control={control} index={index} productId={productId} />
        </div>
      )}
      {availability}
      <TextField
        control={control}
        name={`lines.${index}.notes`}
        label="Observaciones de la línea"
        className="sm:col-span-3"
      />
    </fieldset>
  )
}

/** Alta (`/solicitudes/nueva`) y edición en borrador (`/solicitudes/:id/editar`). */
export function RequestFormPage() {
  const { requestId = "" } = useParams()
  const editing = requestId !== ""
  const query = useRequest(requestId)

  const back = (
    <Button variant="ghost" size="sm" asChild className="w-fit">
      <Link to={editing ? `/solicitudes/${requestId}` : "/solicitudes"}>
        <ArrowLeft aria-hidden="true" />
        {editing ? "Volver a la solicitud" : "Solicitudes"}
      </Link>
    </Button>
  )

  if (!editing) {
    return (
      <div className="flex flex-col gap-6">
        {back}
        <PageHeader
          title="Nueva solicitud"
          description="Se guarda como borrador: después podés adjuntar documentos y enviarla a aprobación."
        />
        <RequestForm key="new" />
      </div>
    )
  }

  return (
    <div className="flex flex-col gap-6">
      {back}
      {query.isPending ? (
        <>
          <span role="status" className="sr-only">
            Cargando solicitud…
          </span>
          <Skeleton className="h-8 w-64" />
          <Skeleton className="h-64 w-full" />
        </>
      ) : query.isError ? (
        <QueryError
          title="No se pudo cargar la solicitud."
          error={query.error}
          onRetry={() => void query.refetch()}
          retrying={query.isFetching}
        />
      ) : (
        <>
          <PageHeader
            title={`Editar ${query.data.number}`}
            description="Solo las solicitudes en borrador se pueden editar."
          />
          {query.data.status === "DRAFT" ? (
            <RequestForm key={query.data.id} request={query.data} />
          ) : (
            <Alert>
              <AlertTitle>La solicitud ya no se puede editar</AlertTitle>
              <AlertDescription>
                Solo se modifican las solicitudes en borrador. Si está pendiente de aprobación,
                retirala desde su detalle para volver a editarla.
              </AlertDescription>
            </Alert>
          )}
        </>
      )}
    </div>
  )
}
