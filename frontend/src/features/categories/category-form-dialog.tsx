import { zodResolver } from "@hookform/resolvers/zod"
import { LoaderCircle } from "lucide-react"
import { useEffect, useState } from "react"
import { useForm, useWatch } from "react-hook-form"

import {
  FieldMessage,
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
  CATEGORY_CODE_FIELDS,
  CATEGORY_FIELDS,
  categorySchema,
  type CategoryFormInput,
  type CategoryFormValues,
} from "@/features/categories/category-schema"
import { useCategoryOptions, useSaveCategory } from "@/features/categories/use-categories"
import { useCustomerOptions, useCustomerScope } from "@/features/customers/use-customers"
import { applyApiErrors } from "@/lib/form-errors"
import { changedFields } from "@/lib/zod-helpers"
import type { Category, CategoryCreate } from "@/types/categories"

interface CategoryFormDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  category?: Category
}

function CategoryForm({ category, onDone }: { category?: Category; onDone: () => void }) {
  const editing = category !== undefined
  const scope = useCustomerScope()
  const [formError, setFormError] = useState<string | null>(null)
  const form = useForm<CategoryFormInput, unknown, CategoryFormValues>({
    resolver: zodResolver(categorySchema),
    defaultValues: {
      name: category?.name ?? "",
      description: category?.description ?? "",
      scope: category
        ? category.customer_id === null
          ? "general"
          : "customer"
        : scope.isExternal
          ? "customer"
          : "general",
      customer_id: category?.customer_id ?? scope.ownCustomer?.id ?? "",
      parent_id: category?.parent_id ?? "",
    },
  })
  const [selectedScope, customerId] = useWatch({
    control: form.control,
    name: ["scope", "customer_id"],
  })
  const customers = useCustomerOptions({
    enabled: !editing && scope.canChooseCustomer,
    onlyActive: true,
  })
  const parents = useCategoryOptions({
    scope: selectedScope,
    customerId: selectedScope === "customer" ? customerId : undefined,
    enabled: selectedScope === "general" || customerId !== "",
    excludeId: category?.id,
    onlyActive: !editing,
  })

  // Al cambiar el ámbito o el cliente, la categoría padre elegida deja de ser válida.
  useEffect(() => {
    if (!editing) form.setValue("parent_id", "")
  }, [editing, form, selectedScope, customerId])
  const save = useSaveCategory()

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null)
    try {
      if (category) {
        const body = changedFields(category, {
          name: values.name,
          description: values.description,
          parent_id: values.parent_id,
        })
        if (Object.keys(body).length > 0) await save.mutateAsync({ id: category.id, body })
      } else {
        const body: CategoryCreate = {
          name: values.name,
          description: values.description,
          parent_id: values.parent_id,
        }
        // Un usuario externo queda forzado a su cliente en el backend: no se envía.
        if (!scope.isExternal) {
          body.customer_id = values.scope === "general" ? null : values.customer_id
        }
        await save.mutateAsync({ body })
      }
      onDone()
    } catch (error) {
      setFormError(
        applyApiErrors(error, form.setError, {
          fields: CATEGORY_FIELDS,
          codeFields: CATEGORY_CODE_FIELDS,
        })
      )
    }
  })

  const scopeLocked = editing || scope.isExternal
  const parentDisabled = selectedScope === "customer" && customerId === ""

  return (
    <Form {...form}>
      <form noValidate onSubmit={onSubmit} className="flex flex-col gap-4" aria-label="Categoría">
        <FormErrorAlert message={formError} />
        <TextField control={form.control} name="name" label="Nombre" required autoFocus />
        <TextareaField control={form.control} name="description" label="Descripción" rows={2} />
        <SelectField
          control={form.control}
          name="scope"
          label="Ámbito"
          disabled={scopeLocked}
          options={[
            { value: "general", label: "General (todos los clientes)", disabled: scope.isExternal },
            { value: "customer", label: "De un cliente" },
          ]}
          description={
            editing
              ? "El ámbito no se puede cambiar."
              : "Las categorías generales solo se administran con alcance global."
          }
        />
        {selectedScope === "customer" &&
          (editing || !scope.canChooseCustomer ? (
            <div className="flex flex-col gap-2">
              <p className="text-sm">
                <span className="text-muted-foreground">Cliente: </span>
                {category?.customer_name ?? scope.ownCustomer?.business_name ?? "—"}
              </p>
              <FieldMessage control={form.control} name="customer_id" />
            </div>
          ) : (
            <SelectField
              control={form.control}
              name="customer_id"
              label="Cliente"
              required
              placeholder={customers.isLoading ? "Cargando clientes…" : "Elegí un cliente"}
              options={customers.options}
            />
          ))}
        <SelectField
          control={form.control}
          name="parent_id"
          label="Categoría padre"
          disabled={parentDisabled}
          placeholder={parents.isLoading ? "Cargando categorías…" : "Ninguna (categoría raíz)"}
          options={parents.options}
          description="Una subcategoría hereda el ámbito de su categoría padre."
        />
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDone} disabled={save.isPending}>
            Cancelar
          </Button>
          <Button type="submit" disabled={save.isPending}>
            {save.isPending && <LoaderCircle className="animate-spin" aria-hidden="true" />}
            {editing ? "Guardar cambios" : "Crear categoría"}
          </Button>
        </DialogFooter>
      </form>
    </Form>
  )
}

export function CategoryFormDialog({ open, onOpenChange, category }: CategoryFormDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{category ? "Editar categoría" : "Nueva categoría"}</DialogTitle>
          <DialogDescription>
            {category ? category.path : "Clasificá los productos en categorías y subcategorías."}
          </DialogDescription>
        </DialogHeader>
        {open && <CategoryForm category={category} onDone={() => onOpenChange(false)} />}
      </DialogContent>
    </Dialog>
  )
}
