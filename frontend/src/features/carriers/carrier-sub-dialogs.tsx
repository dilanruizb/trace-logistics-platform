import { zodResolver } from "@hookform/resolvers/zod"
import { LoaderCircle } from "lucide-react"
import { useMemo, useState } from "react"
import { useForm } from "react-hook-form"

import { CheckboxField, FormErrorAlert, SelectField, TextField } from "@/components/form-fields"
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
import {
  contactSchema,
  serviceSchema,
  type ContactFormInput,
  type ContactFormValues,
  type ServiceFormInput,
  type ServiceFormValues,
} from "@/features/carriers/carrier-schema"
import { useSaveCarrierContact, useSaveCarrierService } from "@/features/carriers/use-carriers"
import { optionsFrom } from "@/lib/catalog-labels"
import { applyApiErrors } from "@/lib/form-errors"
import { SERVICE_TYPE_LABELS } from "@/lib/shipment-labels"
import {
  SERVICE_TYPES,
  type Carrier,
  type CarrierContact,
  type CarrierService,
} from "@/types/shipments"

const SERVICE_OPTIONS = optionsFrom(SERVICE_TYPE_LABELS, SERVICE_TYPES)

function ServiceForm({
  carrier,
  service,
  onDone,
}: {
  carrier: Carrier
  service?: CarrierService
  onDone: () => void
}) {
  const editing = service !== undefined
  const [formError, setFormError] = useState<string | null>(null)
  const schema = useMemo(() => serviceSchema(!editing), [editing])
  const save = useSaveCarrierService(carrier.id)
  const form = useForm<ServiceFormInput, unknown, ServiceFormValues>({
    resolver: zodResolver(schema),
    defaultValues: {
      code: service?.code ?? "",
      name: service?.name ?? "",
      service_type: service?.service_type ?? "STANDARD",
      max_weight_kg: service?.max_weight_kg ?? "",
      max_packages: service?.max_packages !== null && service ? String(service.max_packages) : "",
    },
  })
  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    try {
      const { code, ...rest } = values
      await save.mutateAsync({
        serviceId: service?.id,
        body: editing ? rest : { code, ...rest },
      })
      onDone()
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: ["code", "name", "service_type", "max_weight_kg", "max_packages"],
          codeFields: { carrier_service_code_already_exists: "code" },
        })
      )
    }
  })
  return (
    <Form {...form}>
      <form noValidate onSubmit={onSubmit} className="flex flex-col gap-4" aria-label="Servicio">
        <FormErrorAlert message={formError} />
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField
            control={form.control}
            name="code"
            label="Código"
            required={!editing}
            disabled={editing}
            readOnly={editing}
            inputClassName="font-mono uppercase"
          />
          <TextField control={form.control} name="name" label="Nombre" required />
          <SelectField
            control={form.control}
            name="service_type"
            label="Tipo de servicio"
            required
            options={SERVICE_OPTIONS}
          />
          <TextField
            control={form.control}
            name="max_weight_kg"
            label="Peso máximo por paquete (kg)"
            inputMode="decimal"
            description="Vacío = sin límite."
          />
          <TextField
            control={form.control}
            name="max_packages"
            label="Máximo de paquetes por envío"
            inputMode="numeric"
            description="Vacío = sin límite."
          />
        </div>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDone} disabled={save.isPending}>
            Cancelar
          </Button>
          <Button type="submit" disabled={save.isPending}>
            {save.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            {editing ? "Guardar servicio" : "Crear servicio"}
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

export function ServiceFormDialog({
  carrier,
  service,
  open,
  onOpenChange,
}: {
  carrier: Carrier
  service?: CarrierService
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && (
        <DialogContent className="sm:max-w-xl">
          <DialogHeader>
            <DialogTitle>{service ? `Editar ${service.name}` : "Nuevo servicio"}</DialogTitle>
            <DialogDescription>Servicio de {carrier.name}.</DialogDescription>
          </DialogHeader>
          <ServiceForm carrier={carrier} service={service} onDone={() => onOpenChange(false)} />
        </DialogContent>
      )}
    </Dialog>
  )
}

function ContactForm({
  carrier,
  contact,
  onDone,
}: {
  carrier: Carrier
  contact?: CarrierContact
  onDone: () => void
}) {
  const [formError, setFormError] = useState<string | null>(null)
  const save = useSaveCarrierContact(carrier.id)
  const form = useForm<ContactFormInput, unknown, ContactFormValues>({
    resolver: zodResolver(contactSchema),
    defaultValues: {
      name: contact?.name ?? "",
      role: contact?.role ?? "",
      email: contact?.email ?? "",
      phone: contact?.phone ?? "",
      is_primary: contact?.is_primary ?? carrier.contacts.length === 0,
    },
  })
  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    try {
      await save.mutateAsync({ contactId: contact?.id, body: values })
      onDone()
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: ["name", "role", "email", "phone", "is_primary"],
        })
      )
    }
  })
  return (
    <Form {...form}>
      <form noValidate onSubmit={onSubmit} className="flex flex-col gap-4" aria-label="Contacto">
        <FormErrorAlert message={formError} />
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField control={form.control} name="name" label="Nombre" required autoFocus />
          <TextField control={form.control} name="role" label="Cargo o área" />
          <TextField control={form.control} name="email" label="Email" type="email" />
          <TextField control={form.control} name="phone" label="Teléfono" />
        </div>
        <CheckboxField
          control={form.control}
          name="is_primary"
          label="Contacto principal"
          description="Hay un solo contacto principal: marcar este desmarca el anterior."
        />
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDone} disabled={save.isPending}>
            Cancelar
          </Button>
          <Button type="submit" disabled={save.isPending}>
            {save.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            Guardar contacto
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

export function ContactFormDialog({
  carrier,
  contact,
  open,
  onOpenChange,
}: {
  carrier: Carrier
  contact?: CarrierContact
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && (
        <DialogContent className="sm:max-w-xl">
          <DialogHeader>
            <DialogTitle>{contact ? `Editar ${contact.name}` : "Nuevo contacto"}</DialogTitle>
            <DialogDescription>Contacto de {carrier.name}.</DialogDescription>
          </DialogHeader>
          <ContactForm carrier={carrier} contact={contact} onDone={() => onOpenChange(false)} />
        </DialogContent>
      )}
    </Dialog>
  )
}
