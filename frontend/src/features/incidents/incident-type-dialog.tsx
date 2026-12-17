import { zodResolver } from "@hookform/resolvers/zod"
import { LoaderCircle } from "lucide-react"
import { useMemo, useState } from "react"
import { useForm } from "react-hook-form"

import {
  CheckboxField,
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
import {
  incidentTypeSchema,
  type IncidentTypeFormInput,
  type IncidentTypeFormValues,
} from "@/features/incidents/incident-schema"
import { useSaveIncidentType } from "@/features/incidents/use-incidents"
import { optionsFrom } from "@/lib/catalog-labels"
import { applyApiErrors } from "@/lib/form-errors"
import { INCIDENT_PRIORITY_LABELS } from "@/lib/incident-labels"
import { INCIDENT_PRIORITIES, type IncidentType } from "@/types/incidents"

const PRIORITY_OPTIONS = optionsFrom(INCIDENT_PRIORITY_LABELS, INCIDENT_PRIORITIES)

function TypeForm({ type, onDone }: { type: IncidentType | null; onDone: () => void }) {
  const save = useSaveIncidentType()
  const isCreate = type === null
  const schema = useMemo(() => incidentTypeSchema(isCreate), [isCreate])
  const [formError, setFormError] = useState<string | null>(null)
  const form = useForm<IncidentTypeFormInput, unknown, IncidentTypeFormValues>({
    resolver: zodResolver(schema),
    defaultValues: {
      code: type?.code ?? "",
      name: type?.name ?? "",
      description: type?.description ?? "",
      default_priority: type?.default_priority ?? "NORMAL",
      requires_closure_approval: type?.requires_closure_approval ?? false,
    },
  })
  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    try {
      const { code, ...rest } = values
      await save.mutateAsync(type ? { id: type.id, body: rest } : { body: { code, ...rest } })
      onDone()
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: ["code", "name", "description", "default_priority", "requires_closure_approval"],
          codeFields: { incident_type_code_already_exists: "code" },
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
        aria-label="Tipo de incidencia"
      >
        <FormErrorAlert message={formError} />
        <TextField
          control={form.control}
          name="code"
          label="Código"
          required={isCreate}
          disabled={!isCreate}
          autoComplete="off"
          inputClassName="font-mono uppercase"
          description={
            isCreate ? "Mayúsculas, números y guion bajo. No se puede cambiar después." : undefined
          }
        />
        <TextField control={form.control} name="name" label="Nombre" required maxLength={100} />
        <TextareaField control={form.control} name="description" label="Descripción" />
        <SelectField
          control={form.control}
          name="default_priority"
          label="Prioridad por defecto"
          required
          options={PRIORITY_OPTIONS}
        />
        <CheckboxField
          control={form.control}
          name="requires_closure_approval"
          label="Requiere aprobación para el cierre"
          description="Cierra otra persona distinta de quien resolvió, con permiso de aprobar cierres."
        />
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDone} disabled={save.isPending}>
            Cancelar
          </Button>
          <Button type="submit" disabled={save.isPending}>
            {save.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            {isCreate ? "Crear tipo" : "Guardar"}
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

/** Alta y edición de un tipo de incidencia. `type = null` ⇒ alta. */
export function IncidentTypeDialog({
  open,
  type,
  onOpenChange,
}: {
  open: boolean
  type: IncidentType | null
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && (
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>{type ? `Editar ${type.name}` : "Nuevo tipo de incidencia"}</DialogTitle>
            <DialogDescription>
              Los tipos no se borran: se desactivan y dejan de usarse en altas nuevas.
            </DialogDescription>
          </DialogHeader>
          <TypeForm type={type} onDone={() => onOpenChange(false)} />
        </DialogContent>
      )}
    </Dialog>
  )
}
