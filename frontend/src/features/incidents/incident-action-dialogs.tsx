import { zodResolver } from "@hookform/resolvers/zod"
import { LoaderCircle } from "lucide-react"
import { useState } from "react"
import { useForm } from "react-hook-form"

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
import {
  assignSchema,
  prioritySchema,
  resolveSchema,
  type AssignFormInput,
  type AssignFormValues,
  type PriorityFormInput,
  type PriorityFormValues,
  type ResolveFormInput,
  type ResolveFormValues,
} from "@/features/incidents/incident-schema"
import {
  useAssigneeOptions,
  useAssignIncident,
  useChangeIncidentPriority,
  useResolveIncident,
} from "@/features/incidents/use-incidents"
import { optionsFrom } from "@/lib/catalog-labels"
import { applyApiErrors } from "@/lib/form-errors"
import {
  COMPENSATION_REFERENCE_LABELS,
  INCIDENT_PRIORITY_LABELS,
  INCIDENT_RESULT_LABELS,
} from "@/lib/incident-labels"
import {
  COMPENSATION_REFERENCE_TYPES,
  INCIDENT_PRIORITIES,
  INCIDENT_RESULTS,
  type IncidentDetail,
} from "@/types/incidents"

const RESULT_OPTIONS = optionsFrom(INCIDENT_RESULT_LABELS, INCIDENT_RESULTS)
const COMPENSATION_OPTIONS = optionsFrom(
  COMPENSATION_REFERENCE_LABELS,
  COMPENSATION_REFERENCE_TYPES
)
const PRIORITY_OPTIONS = optionsFrom(INCIDENT_PRIORITY_LABELS, INCIDENT_PRIORITIES)

function Footer({
  pending,
  label,
  onCancel,
}: {
  pending: boolean
  label: string
  onCancel: () => void
}) {
  return (
    <DialogFooter>
      <Button type="button" variant="outline" onClick={onCancel} disabled={pending}>
        Cancelar
      </Button>
      <Button type="submit" disabled={pending}>
        {pending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
        {label}
      </Button>
    </DialogFooter>
  )
}

function AssignForm({ incident, onDone }: { incident: IncidentDetail; onDone: () => void }) {
  const assign = useAssignIncident(incident.id)
  const assignees = useAssigneeOptions(incident.customer_id)
  const [formError, setFormError] = useState<string | null>(null)
  const form = useForm<AssignFormInput, unknown, AssignFormValues>({
    resolver: zodResolver(assignSchema),
    defaultValues: { assignee_id: incident.assignee?.id ?? "", comment: "" },
  })
  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    try {
      await assign.mutateAsync({ assignee_id: values.assignee_id, comment: values.comment })
      onDone()
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: ["assignee_id", "comment"],
          codeFields: { assignee_not_eligible: "assignee_id" },
        })
      )
    }
  })
  return (
    <Form {...form}>
      <form noValidate onSubmit={onSubmit} className="flex flex-col gap-4" aria-label="Asignar">
        <FormErrorAlert message={formError} title="No se pudo asignar" />
        <SelectField
          control={form.control}
          name="assignee_id"
          label="Responsable"
          required
          placeholder={assignees.isLoading ? "Cargando usuarios…" : "Elegí el responsable"}
          options={assignees.options}
          description={
            assignees.isError
              ? "No se pudieron cargar los usuarios."
              : "Usuarios internos activos con permiso de gestionar incidencias."
          }
        />
        <TextareaField control={form.control} name="comment" label="Comentario (opcional)" />
        <Footer pending={assign.isPending} label="Asignar" onCancel={onDone} />
      </form>
    </Form>
  )
}

export function AssignIncidentDialog({
  incident,
  open,
  onOpenChange,
}: {
  incident: IncidentDetail
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && (
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>
              {incident.assignee ? "Reasignar" : "Asignar"} {incident.number}
            </DialogTitle>
            <DialogDescription>Quién se hace cargo de analizar y resolver.</DialogDescription>
          </DialogHeader>
          <AssignForm incident={incident} onDone={() => onOpenChange(false)} />
        </DialogContent>
      )}
    </Dialog>
  )
}

function PriorityForm({ incident, onDone }: { incident: IncidentDetail; onDone: () => void }) {
  const change = useChangeIncidentPriority(incident.id)
  const [formError, setFormError] = useState<string | null>(null)
  const form = useForm<PriorityFormInput, unknown, PriorityFormValues>({
    resolver: zodResolver(prioritySchema),
    defaultValues: { priority: incident.priority, reason: "" },
  })
  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    try {
      await change.mutateAsync(values)
      onDone()
    } catch (error) {
      setFormError(applyApiErrors(error, form.setError, { fields: ["priority", "reason"] }))
    }
  })
  return (
    <Form {...form}>
      <form noValidate onSubmit={onSubmit} className="flex flex-col gap-4" aria-label="Prioridad">
        <FormErrorAlert message={formError} title="No se pudo cambiar la prioridad" />
        <SelectField
          control={form.control}
          name="priority"
          label="Prioridad"
          required
          options={PRIORITY_OPTIONS}
        />
        <TextareaField control={form.control} name="reason" label="Motivo" required />
        <Footer pending={change.isPending} label="Cambiar prioridad" onCancel={onDone} />
      </form>
    </Form>
  )
}

export function PriorityDialog({
  incident,
  open,
  onOpenChange,
}: {
  incident: IncidentDetail
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && (
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Cambiar la prioridad de {incident.number}</DialogTitle>
            <DialogDescription>El cambio y su motivo quedan en el historial.</DialogDescription>
          </DialogHeader>
          <PriorityForm incident={incident} onDone={() => onOpenChange(false)} />
        </DialogContent>
      )}
    </Dialog>
  )
}

function ResolveForm({ incident, onDone }: { incident: IncidentDetail; onDone: () => void }) {
  const resolve = useResolveIncident(incident.id)
  const [formError, setFormError] = useState<string | null>(null)
  const form = useForm<ResolveFormInput, unknown, ResolveFormValues>({
    resolver: zodResolver(resolveSchema),
    defaultValues: {
      cause: "",
      corrective_action: "",
      result: undefined,
      notes: "",
      compensation_type: "",
      compensation_id: "",
    },
  })
  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    try {
      await resolve.mutateAsync({
        cause: values.cause,
        corrective_action: values.corrective_action,
        result: values.result,
        notes: values.notes,
        compensation_reference: values.compensation_type
          ? { type: values.compensation_type, id: values.compensation_id }
          : null,
      })
      onDone()
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: [
            "cause",
            "corrective_action",
            "result",
            "notes",
            "compensation_type",
            "compensation_id",
          ],
          fieldAliases: {
            "compensation_reference.type": "compensation_type",
            "compensation_reference.id": "compensation_id",
          },
          codeFields: { invalid_related_reference: "compensation_id" },
        })
      )
    }
  })
  return (
    <Form {...form}>
      <form noValidate onSubmit={onSubmit} className="flex flex-col gap-4" aria-label="Resolver">
        <FormErrorAlert message={formError} title="No se pudo resolver" />
        <TextareaField control={form.control} name="cause" label="Causa" required />
        <TextareaField
          control={form.control}
          name="corrective_action"
          label="Acción correctiva"
          required
        />
        <SelectField
          control={form.control}
          name="result"
          label="Resultado"
          required
          placeholder="Elegí el resultado"
          options={RESULT_OPTIONS}
        />
        <div className="grid gap-4 sm:grid-cols-2">
          <SelectField
            control={form.control}
            name="compensation_type"
            label="Registro compensatorio"
            placeholder="Sin referencia"
            options={COMPENSATION_OPTIONS}
            description="Si hubo que corregir con un movimiento, devolución o nueva recepción."
          />
          <TextField
            control={form.control}
            name="compensation_id"
            label="Identificador del registro"
            autoComplete="off"
            inputClassName="font-mono"
          />
        </div>
        <TextareaField control={form.control} name="notes" label="Notas (opcional)" />
        <p className="text-xs text-muted-foreground">
          Resolver no modifica inventario, recepciones ni entregas ya confirmados: las correcciones
          se hacen con los procedimientos compensatorios de cada módulo y se referencian acá.
        </p>
        <Footer pending={resolve.isPending} label="Resolver incidencia" onCancel={onDone} />
      </form>
    </Form>
  )
}

export function ResolveIncidentDialog({
  incident,
  open,
  onOpenChange,
}: {
  incident: IncidentDetail
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && (
        <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-xl">
          <DialogHeader>
            <DialogTitle>Resolver {incident.number}</DialogTitle>
            <DialogDescription>
              Registrá la causa, la acción correctiva y el resultado.
            </DialogDescription>
          </DialogHeader>
          <ResolveForm incident={incident} onDone={() => onOpenChange(false)} />
        </DialogContent>
      )}
    </Dialog>
  )
}
