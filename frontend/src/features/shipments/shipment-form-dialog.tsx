import { zodResolver } from "@hookform/resolvers/zod"
import { LoaderCircle } from "lucide-react"
import { useMemo, useState } from "react"
import { useForm, useWatch, type Control } from "react-hook-form"
import { useNavigate } from "react-router"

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
import { Form } from "@/components/ui/form"
import { Separator } from "@/components/ui/separator"
import { useCarrierOptions } from "@/features/carriers/use-carriers"
import {
  SHIPMENT_CODE_FIELDS,
  SHIPMENT_FIELDS,
  destinationToForm,
  shipmentSchema,
  toDestinationBody,
  type ShipmentFormInput,
  type ShipmentFormValues,
} from "@/features/shipments/shipment-schema"
import { useCreateShipment, useUpdateShipment } from "@/features/shipments/use-shipments"
import { SERVICE_TYPE_LABELS } from "@/lib/shipment-labels"
import { applyApiErrors } from "@/lib/form-errors"
import type { Order } from "@/types/orders"
import type { Shipment } from "@/types/shipments"

function ServiceSelect({
  control,
  carriers,
}: {
  control: Control<ShipmentFormInput, unknown, ShipmentFormValues>
  carriers: ReturnType<typeof useCarrierOptions>["carriers"]
}) {
  const carrierId = useWatch({ control, name: "carrier_id" })
  const services = (carriers.find((c) => c.id === carrierId)?.services ?? []).filter(
    (service) => service.is_active
  )
  return (
    <SelectField
      control={control}
      name="carrier_service_id"
      label="Servicio"
      required
      disabled={carrierId === ""}
      placeholder={carrierId === "" ? "Elegí primero el transportista" : "Elegí el servicio"}
      options={services.map((service) => ({
        value: service.id,
        label: `${service.name} (${SERVICE_TYPE_LABELS[service.service_type]})`,
      }))}
    />
  )
}

interface FormProps {
  /** Pedido del que se crea el envío (alta). */
  order?: Order
  /** Envío a editar (solo `PENDING`). */
  shipment?: Shipment
  onDone: () => void
}

function ShipmentForm({ order, shipment, onDone }: FormProps) {
  const navigate = useNavigate()
  const editing = shipment !== undefined
  const requireDestination = (order?.order_type ?? "DISPATCH") === "DISPATCH"
  const [formError, setFormError] = useState<string | null>(null)
  const schema = useMemo(() => shipmentSchema(requireDestination), [requireDestination])
  const carriers = useCarrierOptions({ onlyActive: true })
  const create = useCreateShipment(order?.id ?? "")
  const update = useUpdateShipment(shipment?.id ?? "")
  const pending = create.isPending || update.isPending
  const form = useForm<ShipmentFormInput, unknown, ShipmentFormValues>({
    resolver: zodResolver(schema),
    defaultValues: {
      carrier_id: shipment?.carrier_id ?? "",
      carrier_service_id: shipment?.carrier_service_id ?? "",
      destination: destinationToForm(shipment?.destination ?? order?.destination ?? null),
      notes: shipment?.notes ?? "",
    },
  })

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    const destination = toDestinationBody(values)
    try {
      if (shipment) {
        await update.mutateAsync({
          carrier_id: values.carrier_id,
          carrier_service_id: values.carrier_service_id,
          destination,
          notes: values.notes,
        })
        onDone()
      } else if (order) {
        const created = await create.mutateAsync({
          carrier_id: values.carrier_id,
          carrier_service_id: values.carrier_service_id,
          destination,
          notes: values.notes,
        })
        onDone()
        void navigate(`/envios/${created.id}`)
      }
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: SHIPMENT_FIELDS,
          codeFields: SHIPMENT_CODE_FIELDS,
        })
      )
    }
  })

  return (
    <Form {...form}>
      <form noValidate onSubmit={onSubmit} className="flex flex-col gap-4" aria-label="Envío">
        <FormErrorAlert
          message={formError}
          title={editing ? "No se pudo guardar el envío" : "No se pudo crear el envío"}
        />
        <div className="grid gap-4 sm:grid-cols-2">
          <SelectField
            control={form.control}
            name="carrier_id"
            label="Transportista"
            required
            placeholder={carriers.isLoading ? "Cargando transportistas…" : "Elegí el transportista"}
            options={carriers.options}
          />
          <ServiceSelect control={form.control} carriers={carriers.carriers} />
        </div>
        <Separator />
        <p className="text-sm font-medium">
          {requireDestination ? "Destino de la entrega" : "Datos de quien retira (opcional)"}
        </p>
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField
            control={form.control}
            name="destination.recipient_name"
            label={requireDestination ? "Destinatario" : "Retira"}
            required={requireDestination}
            className="sm:col-span-2"
          />
          <TextField
            control={form.control}
            name="destination.address"
            label="Dirección"
            required={requireDestination}
            className="sm:col-span-2"
          />
          <TextField control={form.control} name="destination.city" label="Localidad" />
          <TextField control={form.control} name="destination.province" label="Provincia" />
          <TextField control={form.control} name="destination.postal_code" label="Código postal" />
          <TextField
            control={form.control}
            name="destination.country_code"
            label="País"
            maxLength={2}
            inputClassName="font-mono uppercase"
          />
          <TextField control={form.control} name="destination.phone" label="Teléfono" />
          <TextField control={form.control} name="destination.email" label="Email" type="email" />
        </div>
        <TextareaField control={form.control} name="notes" label="Observaciones" rows={2} />
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDone} disabled={pending}>
            Cancelar
          </Button>
          <Button type="submit" disabled={pending}>
            {pending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            {editing ? "Guardar cambios" : "Crear envío"}
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

/** Alta de un envío desde un pedido listo para despacho, o edición de un envío pendiente. */
export function ShipmentFormDialog({
  order,
  shipment,
  open,
  onOpenChange,
}: {
  order?: Order
  shipment?: Shipment
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && (
        <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>
              {shipment ? `Editar ${shipment.number}` : `Crear envío de ${order?.number ?? ""}`}
            </DialogTitle>
            <DialogDescription>
              {shipment
                ? "El destino y el transportista solo se editan mientras el envío está pendiente de despacho."
                : "El envío arranca pendiente de despacho; después se arman sus paquetes con la mercadería preparada."}
            </DialogDescription>
          </DialogHeader>
          <ShipmentForm order={order} shipment={shipment} onDone={() => onOpenChange(false)} />
        </DialogContent>
      )}
    </Dialog>
  )
}
