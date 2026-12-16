import { zodResolver } from "@hookform/resolvers/zod"
import { LoaderCircle } from "lucide-react"
import { useState } from "react"
import { useForm } from "react-hook-form"
import { z } from "zod"

import { FormErrorAlert, SelectField } from "@/components/form-fields"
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
import { useAssignableUsers } from "@/features/picking/use-pickers"
import { useAssignPicking } from "@/features/picking/use-picking"
import { applyApiErrors } from "@/lib/form-errors"
import type { PickingOrder } from "@/types/picking"

const schema = z.object({ assigned_to_id: z.string().min(1, "Elegí el operador.") })
type Values = z.infer<typeof schema>

function AssignForm({ picking, onDone }: { picking: PickingOrder; onDone: () => void }) {
  const assign = useAssignPicking()
  const pickers = useAssignableUsers(picking.id)
  const [formError, setFormError] = useState<string | null>(null)
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { assigned_to_id: picking.assigned_to?.id ?? "" },
  })

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    try {
      await assign.mutateAsync({ id: picking.id, userId: values.assigned_to_id })
      onDone()
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: ["assigned_to_id"],
          codeFields: { invalid_assignee: "assigned_to_id" },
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
          name="assigned_to_id"
          label="Operador"
          required
          placeholder={
            pickers.isLoading
              ? "Cargando operadores…"
              : pickers.options.length === 0
                ? "No hay operadores habilitados para este cliente"
                : "Elegí el operador"
          }
          options={pickers.options}
          description={
            pickers.isError
              ? "No se pudieron cargar los operadores."
              : "Usuarios internos activos que pueden preparar pedidos de este cliente."
          }
        />
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDone} disabled={assign.isPending}>
            Cancelar
          </Button>
          <Button type="submit" disabled={assign.isPending}>
            {assign.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            Asignar
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

export function AssignPickingDialog({
  picking,
  open,
  onOpenChange,
}: {
  picking: PickingOrder
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && (
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Asignar {picking.number}</DialogTitle>
            <DialogDescription>
              Quién va a recorrer el depósito y recoger la mercadería.
            </DialogDescription>
          </DialogHeader>
          <AssignForm picking={picking} onDone={() => onOpenChange(false)} />
        </DialogContent>
      )}
    </Dialog>
  )
}
