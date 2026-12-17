import { zodResolver } from "@hookform/resolvers/zod"
import { ArrowLeft, LoaderCircle, X } from "lucide-react"
import { useEffect, useMemo, useState } from "react"
import { useForm, useWatch } from "react-hook-form"
import { Link, useNavigate, useSearchParams } from "react-router"

import {
  FieldMessage,
  FormErrorAlert,
  SelectField,
  TextField,
  TextareaField,
} from "@/components/form-fields"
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
import { EvidencePicker, type PendingEvidence } from "@/features/incidents/evidence-picker"
import {
  INCIDENT_FIELDS,
  incidentSchema,
  isRelatedType,
  toIncidentBody,
  toLocalInput,
  type IncidentFormInput,
  type IncidentFormValues,
} from "@/features/incidents/incident-schema"
import {
  useAssigneeOptions,
  useCreateIncident,
  useIncidentAccess,
  useIncidentTypeOptions,
} from "@/features/incidents/use-incidents"
import { useLots } from "@/features/lots/use-lots"
import { ProductPicker } from "@/features/products/product-picker"
import { useSerials } from "@/features/serials/use-serials"
import { useWarehouseAccess, useWarehouseOptions } from "@/features/warehouses/use-warehouses"
import { applyApiErrors } from "@/lib/form-errors"
import { INCIDENT_PRIORITY_LABELS, INCIDENT_RELATED_LABELS } from "@/lib/incident-labels"
import { optionsFrom } from "@/lib/catalog-labels"
import { uploadIncidentEvidence } from "@/services/incidents"
import { INCIDENT_PRIORITIES, type IncidentRelatedType } from "@/types/incidents"
import type { Product } from "@/types/products"

const PRIORITY_OPTIONS = optionsFrom(INCIDENT_PRIORITY_LABELS, INCIDENT_PRIORITIES)

/** Estado de navegación hacia el detalle cuando alguna evidencia no se pudo subir. */
export interface EvidenceFailureState {
  evidenceFailures?: string[]
}

/**
 * `/incidencias/nueva`: alta de incidencia. Query string opcional: `cliente`, `tipo` (tipo de
 * operación relacionada), `id` y `numero` de la operación relacionada.
 */
export function NewIncidentPage() {
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const scope = useCustomerScope()
  const access = useIncidentAccess()
  const warehouseAccess = useWarehouseAccess()
  const create = useCreateIncident()

  const initialRelated = useMemo(() => {
    const type = searchParams.get("tipo")
    const id = searchParams.get("id")
    if (!isRelatedType(type) || !id) return null
    return { type: type as IncidentRelatedType, id, number: searchParams.get("numero") }
  }, [searchParams])
  const [related, setRelated] = useState(initialRelated)
  const [formError, setFormError] = useState<string | null>(null)
  const [evidences, setEvidences] = useState<PendingEvidence[]>([])
  const [submitting, setSubmitting] = useState(false)
  const [picked, setPicked] = useState<{ customerId: string; product: Product | null }>({
    customerId: "",
    product: null,
  })

  const needsCustomer = !scope.isExternal
  const schema = useMemo(() => incidentSchema(needsCustomer), [needsCustomer])
  const form = useForm<IncidentFormInput, unknown, IncidentFormValues>({
    resolver: zodResolver(schema),
    defaultValues: {
      type_id: "",
      customer_id: searchParams.get("cliente") ?? "",
      warehouse_id: "",
      title: "",
      description: "",
      priority: "",
      occurred_at: toLocalInput(new Date()),
      product_id: "",
      lot_id: "",
      serial_id: "",
      quantity: "",
      assignee_id: "",
    },
  })
  const customerId = useWatch({ control: form.control, name: "customer_id" })
  const typeId = useWatch({ control: form.control, name: "type_id" })
  const product = picked.customerId === customerId ? picked.product : null

  const types = useIncidentTypeOptions({ onlyActive: true })
  const customers = useCustomerOptions({ enabled: scope.canChooseCustomer, onlyActive: true })
  const warehouses = useWarehouseOptions({ enabled: !scope.isExternal && warehouseAccess.canRead })
  const assignees = useAssigneeOptions(customerId || null, access.canManage)
  const lots = useLots(
    { page: 1, page_size: 100, product_id: product?.id },
    { enabled: product?.tracking_type === "LOT" }
  )
  const serials = useSerials(
    { page: 1, page_size: 100, product_id: product?.id },
    { enabled: product?.tracking_type === "SERIAL" }
  )
  const selectedType = types.types.find((type) => type.id === typeId)

  // Cambiar el cliente invalida el producto elegido.
  useEffect(() => {
    if (picked.customerId !== customerId) {
      form.setValue("product_id", "")
      form.setValue("lot_id", "")
      form.setValue("serial_id", "")
    }
  }, [form, customerId, picked.customerId])

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    setSubmitting(true)
    try {
      const incident = await create.mutateAsync(
        toIncidentBody(
          values,
          related ? { type: related.type, id: related.id } : null,
          scope.isExternal
        )
      )
      const failures: string[] = []
      for (const item of evidences) {
        try {
          await uploadIncidentEvidence(incident.id, {
            file: item.file,
            evidence_type: item.evidence_type,
          })
        } catch {
          failures.push(item.file.name)
        }
      }
      const state: EvidenceFailureState | undefined =
        failures.length > 0 ? { evidenceFailures: failures } : undefined
      void navigate(`/incidencias/${incident.id}`, { state })
    } catch (error) {
      setSubmitting(false)
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: INCIDENT_FIELDS,
          codeFields: {
            incident_type_inactive: "type_id",
            future_date_not_allowed: "occurred_at",
            assignee_not_eligible: "assignee_id",
          },
        })
      )
    }
  })

  const back = (
    <Button variant="ghost" size="sm" asChild className="w-fit">
      <Link to="/incidencias">
        <ArrowLeft aria-hidden="true" />
        Incidencias
      </Link>
    </Button>
  )

  return (
    <div className="flex flex-col gap-6">
      {back}
      <div className="flex flex-col gap-1">
        <h1 className="text-2xl font-semibold tracking-tight">Reportar incidencia</h1>
        <p className="text-sm text-muted-foreground">
          Describí qué pasó. Una incidencia no modifica operaciones ya confirmadas: las correcciones
          se hacen con los procedimientos de cada módulo.
        </p>
      </div>
      <Form {...form}>
        <form
          noValidate
          onSubmit={onSubmit}
          className="flex flex-col gap-6"
          aria-label="Nueva incidencia"
        >
          <FormErrorAlert message={formError} title="No se pudo reportar la incidencia" />
          <Card className="gap-4">
            <CardHeader>
              <CardTitle className="text-base">Datos de la incidencia</CardTitle>
            </CardHeader>
            <CardContent className="grid gap-4 sm:grid-cols-2">
              <SelectField
                control={form.control}
                name="type_id"
                label="Tipo de incidencia"
                required
                placeholder={types.isLoading ? "Cargando tipos…" : "Elegí un tipo"}
                options={types.options}
                description={
                  selectedType?.description ??
                  (types.isError ? "No se pudieron cargar los tipos." : undefined)
                }
              />
              <SelectField
                control={form.control}
                name="priority"
                label="Prioridad"
                placeholder={
                  selectedType
                    ? `Según el tipo (${INCIDENT_PRIORITY_LABELS[selectedType.default_priority].toLowerCase()})`
                    : "Según el tipo"
                }
                options={PRIORITY_OPTIONS}
              />
              {!scope.isExternal && (
                <SelectField
                  control={form.control}
                  name="customer_id"
                  label="Cliente"
                  required
                  placeholder={customers.isLoading ? "Cargando clientes…" : "Elegí un cliente"}
                  options={customers.options}
                  disabled={related !== null && searchParams.get("cliente") !== null}
                />
              )}
              {!scope.isExternal && warehouseAccess.canRead && (
                <SelectField
                  control={form.control}
                  name="warehouse_id"
                  label="Depósito"
                  placeholder="Sin depósito"
                  options={warehouses.options}
                />
              )}
              <TextField
                control={form.control}
                name="title"
                label="Título"
                required
                maxLength={200}
                className="sm:col-span-2"
              />
              <TextareaField
                control={form.control}
                name="description"
                label="Descripción"
                required
                rows={5}
                className="sm:col-span-2"
              />
              <TextField
                control={form.control}
                name="occurred_at"
                label="Fecha y hora del hecho"
                type="datetime-local"
                description="No puede ser futura."
              />
              {access.canManage && (
                <SelectField
                  control={form.control}
                  name="assignee_id"
                  label="Responsable"
                  placeholder="Sin asignar"
                  options={assignees.options}
                />
              )}
            </CardContent>
          </Card>

          <Card className="gap-4">
            <CardHeader>
              <CardTitle className="text-base">Operación relacionada</CardTitle>
            </CardHeader>
            <CardContent className="flex flex-col gap-2">
              {related ? (
                <div className="flex items-center gap-2 rounded-md border px-3 py-2 text-sm">
                  <span className="min-w-0 flex-1">
                    {INCIDENT_RELATED_LABELS[related.type]}
                    {related.number && <span className="font-mono"> {related.number}</span>}
                  </span>
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    onClick={() => setRelated(null)}
                    aria-label="Quitar la operación relacionada"
                  >
                    <X aria-hidden="true" />
                    Quitar
                  </Button>
                </div>
              ) : (
                <p className="text-sm text-muted-foreground">
                  Sin operación relacionada. Para vincularla, reportá la incidencia desde el detalle
                  del pedido, envío o recepción.
                </p>
              )}
            </CardContent>
          </Card>

          <Card className="gap-4">
            <CardHeader>
              <CardTitle className="text-base">Producto afectado (opcional)</CardTitle>
            </CardHeader>
            <CardContent className="grid gap-4 sm:grid-cols-2">
              <FormField
                control={form.control}
                name="product_id"
                render={({ field }) => (
                  <FormItem className="sm:col-span-2">
                    <FormLabel>Producto</FormLabel>
                    <FormControl>
                      <ProductPicker
                        value={product}
                        customerId={customerId || undefined}
                        disabled={needsCustomer && customerId === ""}
                        onChange={(next) => {
                          setPicked({ customerId, product: next })
                          field.onChange(next?.id ?? "")
                          form.setValue("lot_id", "")
                          form.setValue("serial_id", "")
                        }}
                      />
                    </FormControl>
                    <FormMessage />
                  </FormItem>
                )}
              />
              {product?.tracking_type === "LOT" && (
                <SelectField
                  control={form.control}
                  name="lot_id"
                  label="Lote"
                  placeholder="Sin lote"
                  options={(lots.data?.items ?? []).map((lot) => ({
                    value: lot.id,
                    label: lot.lot_code,
                  }))}
                />
              )}
              {product?.tracking_type === "SERIAL" && (
                <SelectField
                  control={form.control}
                  name="serial_id"
                  label="Serie"
                  placeholder="Sin serie"
                  options={(serials.data?.items ?? []).map((serial) => ({
                    value: serial.id,
                    label: serial.serial_number,
                  }))}
                />
              )}
              <TextField
                control={form.control}
                name="quantity"
                label="Cantidad afectada"
                inputMode="decimal"
                description="Requiere elegir un producto."
              />
              <FieldMessage control={form.control} name="lot_id" />
              <FieldMessage control={form.control} name="serial_id" />
            </CardContent>
          </Card>

          <Card className="gap-4">
            <CardHeader>
              <CardTitle className="text-base">Evidencias (opcional)</CardTitle>
            </CardHeader>
            <CardContent>
              <EvidencePicker value={evidences} onChange={setEvidences} disabled={submitting} />
            </CardContent>
          </Card>

          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" asChild>
              <Link to="/incidencias">Cancelar</Link>
            </Button>
            <Button type="submit" disabled={submitting}>
              {submitting && <LoaderCircle className="animate-spin" aria-hidden="true" />}
              Reportar incidencia
            </Button>
          </div>
        </form>
      </Form>
    </div>
  )
}
