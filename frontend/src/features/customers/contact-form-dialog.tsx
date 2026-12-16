import { zodResolver } from "@hookform/resolvers/zod"
import { LoaderCircle } from "lucide-react"
import { useState } from "react"
import { useForm } from "react-hook-form"

import { CheckboxField, FormErrorAlert, TextField, TextareaField } from "@/components/form-fields"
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
  CONTACT_FIELDS,
  contactSchema,
  type ContactFormInput,
  type ContactFormValues,
} from "@/features/customers/customer-schema"
import { useSaveContact } from "@/features/customers/use-customers"
import { applyApiErrors } from "@/lib/form-errors"
import { changedFields } from "@/lib/zod-helpers"
import type { CustomerContact } from "@/types/customers"

interface ContactFormDialogProps {
  customerId: string
  open: boolean
  onOpenChange: (open: boolean) => void
  contact?: CustomerContact
}

function ContactForm({
  customerId,
  contact,
  onDone,
}: {
  customerId: string
  contact?: CustomerContact
  onDone: () => void
}) {
  const [formError, setFormError] = useState<string | null>(null)
  const form = useForm<ContactFormInput, unknown, ContactFormValues>({
    resolver: zodResolver(contactSchema),
    defaultValues: {
      full_name: contact?.full_name ?? "",
      position: contact?.position ?? "",
      email: contact?.email ?? "",
      phone: contact?.phone ?? "",
      is_primary: contact?.is_primary ?? false,
      notes: contact?.notes ?? "",
    },
  })
  const save = useSaveContact(customerId)

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    try {
      if (contact) {
        const body = changedFields(contact, values)
        if (Object.keys(body).length > 0) await save.mutateAsync({ contactId: contact.id, body })
      } else {
        await save.mutateAsync({ body: values })
      }
      onDone()
    } catch (error) {
      setFormError(applyApiErrors(error, form.setError, { fields: CONTACT_FIELDS }))
    }
  })

  return (
    <Form {...form}>
      <form noValidate onSubmit={onSubmit} className="flex flex-col gap-4" aria-label="Contacto">
        <FormErrorAlert message={formError} />
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField
            control={form.control}
            name="full_name"
            label="Nombre y apellido"
            required
            autoFocus
          />
          <TextField control={form.control} name="position" label="Cargo" />
          <TextField control={form.control} name="email" label="Email" type="email" />
          <TextField control={form.control} name="phone" label="Teléfono" type="tel" />
        </div>
        <CheckboxField
          control={form.control}
          name="is_primary"
          label="Contacto principal"
          description="Si ya hay un contacto principal, deja de serlo."
        />
        <TextareaField control={form.control} name="notes" label="Observaciones" />
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDone} disabled={save.isPending}>
            Cancelar
          </Button>
          <Button type="submit" disabled={save.isPending}>
            {save.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            {contact ? "Guardar cambios" : "Agregar contacto"}
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

export function ContactFormDialog({
  customerId,
  open,
  onOpenChange,
  contact,
}: ContactFormDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>{contact ? "Editar contacto" : "Nuevo contacto"}</DialogTitle>
          <DialogDescription>Persona de contacto del cliente.</DialogDescription>
        </DialogHeader>
        {open && (
          <ContactForm
            customerId={customerId}
            contact={contact}
            onDone={() => onOpenChange(false)}
          />
        )}
      </DialogContent>
    </Dialog>
  )
}
