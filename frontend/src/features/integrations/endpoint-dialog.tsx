import { zodResolver } from "@hookform/resolvers/zod"
import { LoaderCircle } from "lucide-react"
import { useMemo, useState } from "react"
import { Controller, useForm } from "react-hook-form"

import { CheckboxField, FormErrorAlert, SelectField, TextField } from "@/components/form-fields"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Form } from "@/components/ui/form"
import { useCustomerOptions, useCustomerScope } from "@/features/customers/use-customers"
import {
  endpointSchema,
  type EndpointFormInput,
  type EndpointFormValues,
} from "@/features/integrations/endpoint-schema"
import { useSaveIntegrationEndpoint } from "@/features/integrations/use-integrations"
import { applyApiErrors } from "@/lib/form-errors"
import { eventLabel } from "@/lib/notification-labels"
import { NOTIFICATION_EVENT_TYPES, type IntegrationEndpoint } from "@/types/notifications"

function EndpointForm({
  endpoint,
  onDone,
}: {
  endpoint: IntegrationEndpoint | null
  onDone: () => void
}) {
  const save = useSaveIntegrationEndpoint()
  const scope = useCustomerScope()
  const isCreate = endpoint === null
  // Un usuario interno elige el cliente al crear; el backend valida igualmente el alcance.
  const needsCustomer = isCreate && !scope.isExternal
  const customers = useCustomerOptions({ enabled: needsCustomer && scope.canChooseCustomer })
  const schema = useMemo(() => endpointSchema(needsCustomer), [needsCustomer])
  const [formError, setFormError] = useState<string | null>(null)
  const form = useForm<EndpointFormInput, unknown, EndpointFormValues>({
    resolver: zodResolver(schema),
    defaultValues: {
      customer_id: endpoint?.customer_id ?? "",
      name: endpoint?.name ?? "",
      url: endpoint?.url ?? "",
      secret_env: endpoint?.secret_env ?? "",
      event_types: endpoint?.event_types ?? [],
      is_active: endpoint?.is_active ?? true,
    },
  })
  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    try {
      const { customer_id, secret_env, ...rest } = values
      const body = { ...rest, secret_env: secret_env || null }
      await save.mutateAsync(
        endpoint
          ? { id: endpoint.id, body }
          : { body: customer_id ? { customer_id, ...body } : body }
      )
      onDone()
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: ["customer_id", "name", "url", "secret_env", "event_types", "is_active"],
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
        aria-label="Endpoint de integración"
      >
        <FormErrorAlert message={formError} />
        {needsCustomer && (
          <SelectField
            control={form.control}
            name="customer_id"
            label="Cliente"
            required
            placeholder="Elegí un cliente"
            options={customers.options}
            description={
              customers.isError
                ? "No se pudieron cargar los clientes."
                : customers.truncated
                  ? "Se muestran los primeros 100 clientes."
                  : undefined
            }
          />
        )}
        <TextField control={form.control} name="name" label="Nombre" required maxLength={100} />
        <TextField
          control={form.control}
          name="url"
          label="URL"
          required
          type="url"
          autoComplete="off"
          placeholder="https://sistema-cliente.example/webhooks/trace"
          description="En producción el backend exige https."
        />
        <TextField
          control={form.control}
          name="secret_env"
          label="Variable de entorno del secreto"
          autoComplete="off"
          inputClassName="font-mono"
          placeholder="WEBHOOK_SECRET_ACME"
          description="Es solo el NOMBRE de la variable configurada en el servidor. Nunca escribas el secreto aquí: no se guarda en la base de datos."
        />
        <Controller
          control={form.control}
          name="event_types"
          render={({ field, fieldState }) => (
            <fieldset className="flex flex-col gap-2">
              <legend className="mb-1 text-sm font-medium">Eventos</legend>
              <div className="grid gap-2 sm:grid-cols-2">
                {NOTIFICATION_EVENT_TYPES.map((event) => (
                  <label key={event} className="flex items-center gap-2 text-sm">
                    <Checkbox
                      checked={field.value.includes(event)}
                      onCheckedChange={(checked) =>
                        field.onChange(
                          checked === true
                            ? [...field.value, event]
                            : field.value.filter((value) => value !== event)
                        )
                      }
                    />
                    {eventLabel(event)}
                  </label>
                ))}
              </div>
              {fieldState.error && (
                <p role="alert" className="text-sm text-destructive">
                  {fieldState.error.message}
                </p>
              )}
            </fieldset>
          )}
        />
        <CheckboxField control={form.control} name="is_active" label="Endpoint activo" />
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDone} disabled={save.isPending}>
            Cancelar
          </Button>
          <Button type="submit" disabled={save.isPending}>
            {save.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            {isCreate ? "Crear endpoint" : "Guardar"}
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

/** Alta y edición de un endpoint de webhook saliente. `endpoint = null` ⇒ alta. */
export function EndpointDialog({
  open,
  endpoint,
  onOpenChange,
}: {
  open: boolean
  endpoint: IntegrationEndpoint | null
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && (
        <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>{endpoint ? `Editar ${endpoint.name}` : "Nuevo endpoint"}</DialogTitle>
            <DialogDescription>
              Webhook saliente firmado con HMAC-SHA256 (cabecera X-Trace-Signature).
            </DialogDescription>
          </DialogHeader>
          <EndpointForm endpoint={endpoint} onDone={() => onOpenChange(false)} />
        </DialogContent>
      )}
    </Dialog>
  )
}
