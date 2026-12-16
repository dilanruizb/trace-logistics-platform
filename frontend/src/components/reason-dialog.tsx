import { zodResolver } from "@hookform/resolvers/zod"
import { LoaderCircle } from "lucide-react"
import { useMemo, useState, type ReactNode } from "react"
import { useForm } from "react-hook-form"
import { z } from "zod"

import type { ConfirmRequest } from "@/components/confirm-dialog"
import { FormErrorAlert, TextareaField } from "@/components/form-fields"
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
import { applyApiErrors } from "@/lib/form-errors"

/** Acción crítica que pide un motivo (cerrar, revertir, cancelar, liberar...). */
export interface ReasonRequest {
  title: string
  description: ReactNode
  confirmLabel: string
  destructive?: boolean
  /** Etiqueta del campo (por defecto "Motivo"). */
  label?: string
  /** Motivo obligatorio (por defecto `true`). */
  required?: boolean
  /** Largo mínimo cuando se informa (por defecto 1). */
  minLength?: number
  /** Largo máximo (por defecto 500). */
  maxLength?: number
  /** Nombre del campo en el backend (por defecto `reason`), para asignar sus errores 422. */
  fieldName?: string
  /** Ejecuta la acción con el motivo (`null` si es opcional y quedó vacío). */
  onConfirm: (reason: string | null) => Promise<unknown>
}

/**
 * Cambio de estado a confirmar: un `ConfirmRequest` simple o un `ReasonRequest` cuando la
 * transición exige motivo (p. ej. reactivar un lote o una serie).
 */
export type StatusChangeRequest =
  { kind: "confirm"; request: ConfirmRequest } | { kind: "reason"; request: ReasonRequest }

function reasonSchema(required: boolean, min: number, max: number) {
  return z.object({
    reason: z
      .string()
      .trim()
      .max(max, `Máximo ${max} caracteres.`)
      .refine((value) => !required || value.length > 0, "Ingresá el motivo.")
      .refine(
        (value) => value.length === 0 || value.length >= min,
        `El motivo debe tener al menos ${min} caracteres.`
      ),
  })
}

type ReasonInput = z.input<ReturnType<typeof reasonSchema>>
type ReasonValues = z.output<ReturnType<typeof reasonSchema>>

function ReasonForm({ request, onClose }: { request: ReasonRequest; onClose: () => void }) {
  const required = request.required ?? true
  const min = request.minLength ?? 1
  const max = request.maxLength ?? 500
  const schema = useMemo(() => reasonSchema(required, min, max), [required, min, max])
  const [formError, setFormError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const form = useForm<ReasonInput, unknown, ReasonValues>({
    resolver: zodResolver(schema),
    defaultValues: { reason: "" },
  })

  const onSubmit = form.handleSubmit(async ({ reason }) => {
    setFormError(null)
    setPending(true)
    try {
      await request.onConfirm(reason === "" ? null : reason)
      onClose()
    } catch (error) {
      setPending(false)
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: ["reason"],
          fieldAliases: { [request.fieldName ?? "reason"]: "reason" },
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
        aria-label={request.title}
      >
        <FormErrorAlert message={formError} title="No se pudo completar la acción" />
        <TextareaField
          control={form.control}
          name="reason"
          label={request.label ?? "Motivo"}
          required={required}
          placeholder={
            min > 1 ? `Entre ${min} y ${max} caracteres.` : required ? undefined : "Opcional."
          }
        />
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onClose} disabled={pending}>
            Cancelar
          </Button>
          <Button
            type="submit"
            variant={request.destructive ? "destructive" : "default"}
            disabled={pending}
          >
            {pending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            {request.confirmLabel}
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

/** Diálogo de confirmación con motivo. Abierto mientras `request` no sea `null`. */
export function ReasonDialog({
  request,
  onClose,
}: {
  request: ReasonRequest | null
  onClose: () => void
}) {
  return (
    <Dialog open={request !== null} onOpenChange={(open) => !open && onClose()}>
      {request && (
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>{request.title}</DialogTitle>
            <DialogDescription>{request.description}</DialogDescription>
          </DialogHeader>
          <ReasonForm key={request.title} request={request} onClose={onClose} />
        </DialogContent>
      )}
    </Dialog>
  )
}
