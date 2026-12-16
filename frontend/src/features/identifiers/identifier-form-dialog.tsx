import { zodResolver } from "@hookform/resolvers/zod"
import { LoaderCircle } from "lucide-react"
import { useState } from "react"
import { useForm, useWatch } from "react-hook-form"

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
  IDENTIFIER_CODE_FIELDS,
  IDENTIFIER_FIELDS,
  identifierSchema,
  type IdentifierFormInput,
  type IdentifierFormValues,
} from "@/features/identifiers/identifier-schema"
import { useCreateIdentifier } from "@/features/identifiers/use-identifiers"
import { BARCODE_FORMAT_LABELS, IDENTIFIER_TYPE_LABELS, optionsFrom } from "@/lib/catalog-labels"
import { applyApiErrors } from "@/lib/form-errors"
import { BARCODE_FORMATS, IDENTIFIER_TYPES, type IdentifierCreate } from "@/types/identifiers"

const TYPE_OPTIONS = optionsFrom(IDENTIFIER_TYPE_LABELS, IDENTIFIER_TYPES)
const FORMAT_OPTIONS = optionsFrom(BARCODE_FORMAT_LABELS, BARCODE_FORMATS)

function IdentifierForm({ productId, onDone }: { productId: string; onDone: () => void }) {
  const [formError, setFormError] = useState<string | null>(null)
  const form = useForm<IdentifierFormInput, unknown, IdentifierFormValues>({
    resolver: zodResolver(identifierSchema),
    defaultValues: {
      identifier_type: "BARCODE",
      barcode_format: "EAN_13",
      value: "",
      is_primary: false,
      notes: "",
    },
  })
  const type = useWatch({ control: form.control, name: "identifier_type" })
  const create = useCreateIdentifier(productId)

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    const body: IdentifierCreate = {
      identifier_type: values.identifier_type,
      is_primary: values.is_primary,
      notes: values.notes,
    }
    if (values.identifier_type === "BARCODE" && values.barcode_format !== "") {
      body.barcode_format = values.barcode_format
      body.value = values.value
    }
    // INTERNAL: si no se informa valor, el backend genera uno. QR: siempre lo genera el backend.
    if (values.identifier_type === "INTERNAL" && values.value !== "") body.value = values.value
    try {
      await create.mutateAsync(body)
      onDone()
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: IDENTIFIER_FIELDS,
          codeFields: IDENTIFIER_CODE_FIELDS,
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
        aria-label="Identificador"
      >
        <FormErrorAlert message={formError} />
        <SelectField
          control={form.control}
          name="identifier_type"
          label="Tipo"
          required
          options={TYPE_OPTIONS}
        />
        {type === "BARCODE" && (
          <>
            <SelectField
              control={form.control}
              name="barcode_format"
              label="Formato"
              required
              placeholder="Elegí el formato"
              options={FORMAT_OPTIONS}
            />
            <TextField
              control={form.control}
              name="value"
              label="Código de barras"
              required
              autoFocus
              autoComplete="off"
              inputClassName="font-mono"
              description="Cargá el código existente del producto (podés escanearlo). TRACE valida el dígito verificador."
            />
          </>
        )}
        {type === "INTERNAL" && (
          <TextField
            control={form.control}
            name="value"
            label="Valor"
            autoComplete="off"
            inputClassName="font-mono"
            description="Opcional. Si lo dejás vacío, TRACE genera un código interno."
          />
        )}
        {type === "QR" && (
          <p className="rounded-md border bg-muted/40 p-3 text-sm text-muted-foreground">
            TRACE genera un valor opaco (sin datos del cliente ni del producto) y lo codifica en el
            QR.
          </p>
        )}
        <CheckboxField control={form.control} name="is_primary" label="Identificador principal" />
        <TextareaField control={form.control} name="notes" label="Observaciones" rows={2} />
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDone} disabled={create.isPending}>
            Cancelar
          </Button>
          <Button type="submit" disabled={create.isPending}>
            {create.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            Agregar identificador
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

export function IdentifierFormDialog({
  productId,
  open,
  onOpenChange,
}: {
  productId: string
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Nuevo identificador</DialogTitle>
          <DialogDescription>Código de barras, código interno o QR del producto.</DialogDescription>
        </DialogHeader>
        {open && <IdentifierForm productId={productId} onDone={() => onOpenChange(false)} />}
      </DialogContent>
    </Dialog>
  )
}
