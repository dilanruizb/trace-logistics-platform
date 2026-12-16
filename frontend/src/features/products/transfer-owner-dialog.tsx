import { zodResolver } from "@hookform/resolvers/zod"
import { ArrowRightLeft, LoaderCircle, TriangleAlert } from "lucide-react"
import { useState } from "react"
import { useForm, useWatch } from "react-hook-form"

import { FormErrorAlert, SelectField, TextareaField } from "@/components/form-fields"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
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
import { useCategoryOptions } from "@/features/categories/use-categories"
import { useCustomerOptions } from "@/features/customers/use-customers"
import {
  TRANSFER_CODE_FIELDS,
  TRANSFER_FIELDS,
  transferSchema,
  type TransferFormInput,
  type TransferFormValues,
} from "@/features/products/product-schema"
import { useTransferProductOwner } from "@/features/products/use-products"
import { applyApiErrors } from "@/lib/form-errors"
import type { Product } from "@/types/products"

function TransferForm({ product, onDone }: { product: Product; onDone: () => void }) {
  const [step, setStep] = useState<"form" | "confirm">("form")
  const [formError, setFormError] = useState<string | null>(null)
  const form = useForm<TransferFormInput, unknown, TransferFormValues>({
    resolver: zodResolver(transferSchema),
    defaultValues: { target_customer_id: "", reason: "", category_id: "" },
  })
  const target = useWatch({ control: form.control, name: "target_customer_id" })
  const customers = useCustomerOptions({ onlyActive: true })
  const categories = useCategoryOptions({ customerId: target, enabled: target !== "" })
  const transfer = useTransferProductOwner(product.id)

  const customerOptions = customers.options.filter((option) => option.value !== product.customer_id)
  const targetName = customerOptions.find((option) => option.value === target)?.label ?? ""

  const review = form.handleSubmit(() => {
    setFormError(null)
    setStep("confirm")
  })

  const confirm = form.handleSubmit(async (values) => {
    setFormError(null)
    try {
      await transfer.mutateAsync(values)
      onDone()
    } catch (error) {
      setStep("form")
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: TRANSFER_FIELDS,
          codeFields: TRANSFER_CODE_FIELDS,
        })
      )
    }
  })

  if (step === "confirm") {
    return (
      <div className="flex flex-col gap-4">
        <Alert variant="destructive">
          <TriangleAlert aria-hidden="true" />
          <AlertTitle>Confirmá la transferencia</AlertTitle>
          <AlertDescription>
            <p>
              El producto <strong>{product.sku}</strong> pasará de{" "}
              <strong>{product.customer_name}</strong> a <strong>{targetName}</strong>, junto con
              sus identificadores, lotes y números de serie. La operación queda registrada en
              auditoría.
            </p>
          </AlertDescription>
        </Alert>
        <DialogFooter>
          <Button variant="outline" onClick={() => setStep("form")} disabled={transfer.isPending}>
            Volver
          </Button>
          <Button
            variant="destructive"
            onClick={() => void confirm()}
            disabled={transfer.isPending}
          >
            {transfer.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            Confirmar transferencia
          </Button>
        </DialogFooter>
      </div>
    )
  }

  return (
    <Form {...form}>
      <form
        noValidate
        onSubmit={review}
        className="flex flex-col gap-4"
        aria-label="Transferir propietario"
      >
        <FormErrorAlert message={formError} title="No se pudo transferir" />
        <p className="text-sm">
          <span className="text-muted-foreground">Propietario actual: </span>
          {product.customer_name}
        </p>
        <SelectField
          control={form.control}
          name="target_customer_id"
          label="Cliente destino"
          required
          placeholder={customers.isLoading ? "Cargando clientes…" : "Elegí un cliente"}
          options={customerOptions}
        />
        <SelectField
          control={form.control}
          name="category_id"
          label="Categoría en el cliente destino"
          disabled={target === ""}
          placeholder={categories.isLoading ? "Cargando categorías…" : "Sin categoría"}
          options={categories.options}
          description="Opcional. La categoría actual puede no ser válida para el nuevo cliente."
        />
        <TextareaField
          control={form.control}
          name="reason"
          label="Motivo"
          required
          placeholder="Explicá por qué se transfiere el producto (10 a 500 caracteres)."
        />
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDone}>
            Cancelar
          </Button>
          <Button type="submit">
            <ArrowRightLeft aria-hidden="true" />
            Continuar
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

/** Transferencia controlada del producto a otro cliente (motivo obligatorio y confirmación). */
export function TransferOwnerDialog({
  product,
  open,
  onOpenChange,
}: {
  product: Product
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Transferir propietario</DialogTitle>
          <DialogDescription>
            {product.sku} · {product.name}
          </DialogDescription>
        </DialogHeader>
        {open && <TransferForm product={product} onDone={() => onOpenChange(false)} />}
      </DialogContent>
    </Dialog>
  )
}
