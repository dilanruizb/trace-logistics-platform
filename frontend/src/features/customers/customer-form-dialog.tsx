import { zodResolver } from "@hookform/resolvers/zod"
import { LoaderCircle } from "lucide-react"
import { useState } from "react"
import { useForm } from "react-hook-form"

import { FormErrorAlert, TextField, TextareaField } from "@/components/form-fields"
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
  CUSTOMER_FIELDS,
  customerSchema,
  type CustomerFormInput,
  type CustomerFormValues,
} from "@/features/customers/customer-schema"
import { useCreateCustomer, useUpdateCustomer } from "@/features/customers/use-customers"
import { applyApiErrors } from "@/lib/form-errors"
import { changedFields } from "@/lib/zod-helpers"
import type { Customer } from "@/types/customers"

interface CustomerFormDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** Cliente a editar; sin él, el formulario es de alta. */
  customer?: Customer
  onSaved?: (customer: Customer) => void
}

function toInput(customer?: Customer): CustomerFormInput {
  return {
    business_name: customer?.business_name ?? "",
    tax_identifier: customer?.tax_identifier ?? "",
    trade_name: customer?.trade_name ?? "",
    email: customer?.email ?? "",
    phone: customer?.phone ?? "",
    address: customer?.address ?? "",
    city: customer?.city ?? "",
    province: customer?.province ?? "",
    country_code: customer?.country_code ?? "AR",
    notes: customer?.notes ?? "",
  }
}

function CustomerForm({
  customer,
  onDone,
  onSaved,
}: {
  customer?: Customer
  onDone: () => void
  onSaved?: (customer: Customer) => void
}) {
  const editing = customer !== undefined
  const [formError, setFormError] = useState<string | null>(null)
  const form = useForm<CustomerFormInput, unknown, CustomerFormValues>({
    resolver: zodResolver(customerSchema),
    defaultValues: toInput(customer),
  })
  const create = useCreateCustomer()
  const update = useUpdateCustomer(customer?.id ?? "")
  const pending = create.isPending || update.isPending

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    try {
      let saved: Customer
      if (customer) {
        // La identificación fiscal no se edita: no se envía en el PATCH.
        const editable: Partial<CustomerFormValues> = { ...values }
        delete editable.tax_identifier
        const body = changedFields(customer, editable)
        saved = Object.keys(body).length > 0 ? await update.mutateAsync(body) : customer
      } else {
        saved = await create.mutateAsync(values)
      }
      onDone()
      onSaved?.(saved)
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: CUSTOMER_FIELDS,
          codeFields: { tax_identifier_already_exists: "tax_identifier" },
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
        aria-label={editing ? "Editar cliente" : "Nuevo cliente"}
      >
        <FormErrorAlert message={formError} />
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField
            control={form.control}
            name="business_name"
            label="Razón social"
            required
            autoFocus
          />
          <TextField control={form.control} name="trade_name" label="Nombre comercial" />
          <TextField
            control={form.control}
            name="tax_identifier"
            label="Identificación fiscal"
            required={!editing}
            readOnly={editing}
            disabled={editing}
            description={
              editing
                ? "La identificación fiscal no se puede modificar."
                : "CUIT u otro identificador."
            }
          />
          <TextField
            control={form.control}
            name="email"
            label="Email"
            type="email"
            autoComplete="off"
          />
          <TextField control={form.control} name="phone" label="Teléfono" type="tel" />
          <TextField control={form.control} name="address" label="Dirección" />
          <TextField control={form.control} name="city" label="Localidad" />
          <TextField control={form.control} name="province" label="Provincia" />
          <TextField
            control={form.control}
            name="country_code"
            label="País"
            required
            maxLength={2}
            inputClassName="uppercase"
            description="Código ISO 3166-1 de 2 letras (AR, UY, CL…)."
          />
        </div>
        <TextareaField control={form.control} name="notes" label="Observaciones" />
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDone} disabled={pending}>
            Cancelar
          </Button>
          <Button type="submit" disabled={pending}>
            {pending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            {editing ? "Guardar cambios" : "Crear cliente"}
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

/** Alta y edición de clientes. */
export function CustomerFormDialog({
  open,
  onOpenChange,
  customer,
  onSaved,
}: CustomerFormDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{customer ? "Editar cliente" : "Nuevo cliente"}</DialogTitle>
          <DialogDescription>
            {customer
              ? `Modificá los datos de ${customer.business_name}.`
              : "Registrá un cliente comercial cuya mercadería se gestiona en TRACE."}
          </DialogDescription>
        </DialogHeader>
        {open && (
          <CustomerForm customer={customer} onDone={() => onOpenChange(false)} onSaved={onSaved} />
        )}
      </DialogContent>
    </Dialog>
  )
}
