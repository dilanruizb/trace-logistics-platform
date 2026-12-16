import { zodResolver } from "@hookform/resolvers/zod"
import { LoaderCircle } from "lucide-react"
import { useState } from "react"
import { useForm, useWatch } from "react-hook-form"

import { CheckboxField, FormErrorAlert, SelectField } from "@/components/form-fields"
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
  POLICY_CODE_FIELDS,
  POLICY_FIELDS,
  policyDefaults,
  policySchema,
  toPolicyBody,
  toPolicyUpdateBody,
  type PolicyFormInput,
  type PolicyFormValues,
} from "@/features/approvals/policy-schema"
import { useSaveApprovalPolicy } from "@/features/approvals/use-approval-policies"
import { optionsFrom } from "@/lib/catalog-labels"
import { applyApiErrors } from "@/lib/form-errors"
import { REQUEST_TYPE_LABELS } from "@/lib/order-labels"
import type { SelectOption } from "@/components/form-fields"
import { REQUEST_TYPES, type ApprovalPolicy } from "@/types/requests"

const TYPE_OPTIONS = optionsFrom(REQUEST_TYPE_LABELS, REQUEST_TYPES)
const COUNT_OPTIONS = [
  { value: "1", label: "1 aprobación" },
  { value: "2", label: "2 aprobaciones" },
  { value: "3", label: "3 aprobaciones" },
]

function PolicyForm({
  policy,
  customerOptions,
  onDone,
}: {
  policy?: ApprovalPolicy
  customerOptions: readonly SelectOption[]
  onDone: () => void
}) {
  const editing = policy !== undefined
  const [formError, setFormError] = useState<string | null>(null)
  const save = useSaveApprovalPolicy()
  const form = useForm<PolicyFormInput, unknown, PolicyFormValues>({
    resolver: zodResolver(policySchema),
    defaultValues: policyDefaults(policy),
  })
  const requiresApproval = useWatch({ control: form.control, name: "requires_approval" })
  // Al editar, el cliente se muestra con el nombre que trae la política (aunque no esté en la lista).
  const scopedOptions =
    policy?.customer_id && !customerOptions.some((option) => option.value === policy.customer_id)
      ? [
          { value: policy.customer_id, label: policy.customer_name ?? policy.customer_id },
          ...customerOptions,
        ]
      : customerOptions

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    try {
      if (policy) {
        await save.mutateAsync({ id: policy.id, body: toPolicyUpdateBody(values) })
      } else {
        await save.mutateAsync({ body: toPolicyBody(values) })
      }
      onDone()
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: POLICY_FIELDS,
          codeFields: POLICY_CODE_FIELDS,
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
        aria-label="Política de aprobación"
      >
        <FormErrorAlert message={formError} />
        <SelectField
          control={form.control}
          name="customer_id"
          label="Cliente"
          placeholder="Todos los clientes (por defecto)"
          options={scopedOptions}
          disabled={editing}
          description={editing ? "El alcance de una política no se modifica." : undefined}
        />
        <SelectField
          control={form.control}
          name="request_type"
          label="Tipo de solicitud"
          placeholder="Todos los tipos"
          options={TYPE_OPTIONS}
          disabled={editing}
        />
        <CheckboxField
          control={form.control}
          name="requires_approval"
          label="Requiere aprobación"
          description="Sin aprobación, la solicitud se aprueba y convierte al enviarla."
        />
        {requiresApproval && (
          <>
            <SelectField
              control={form.control}
              name="required_approvals"
              label="Aprobaciones requeridas"
              required
              options={COUNT_OPTIONS}
            />
            <CheckboxField
              control={form.control}
              name="allow_self_approval"
              label="Permitir autoaprobación"
              description="El solicitante puede aprobar su propia solicitud."
            />
          </>
        )}
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDone} disabled={save.isPending}>
            Cancelar
          </Button>
          <Button type="submit" disabled={save.isPending}>
            {save.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            {editing ? "Guardar cambios" : "Crear política"}
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

export function PolicyFormDialog({
  open,
  onOpenChange,
  policy,
  customerOptions,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  policy?: ApprovalPolicy
  customerOptions: readonly SelectOption[]
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && (
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>{policy ? "Editar política" : "Nueva política de aprobación"}</DialogTitle>
            <DialogDescription>
              Se aplica la más específica activa: cliente y tipo, cliente, tipo y, por último, la
              global. Cambiarla no afecta a las solicitudes ya enviadas.
            </DialogDescription>
          </DialogHeader>
          <PolicyForm
            policy={policy}
            customerOptions={customerOptions}
            onDone={() => onOpenChange(false)}
          />
        </DialogContent>
      )}
    </Dialog>
  )
}
