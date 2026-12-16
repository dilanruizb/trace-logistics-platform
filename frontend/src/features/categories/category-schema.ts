import { z } from "zod"

import { optionalText, requiredText } from "@/lib/zod-helpers"

export const categorySchema = z
  .object({
    name: requiredText(120, "Ingresá el nombre de la categoría."),
    description: optionalText(500),
    scope: z.enum(["general", "customer"]),
    customer_id: z.string(),
    parent_id: z.string().transform((value) => (value === "" ? null : value)),
  })
  .superRefine((values, ctx) => {
    if (values.scope === "customer" && values.customer_id === "") {
      ctx.addIssue({
        code: "custom",
        path: ["customer_id"],
        message: "Elegí el cliente de la categoría.",
      })
    }
  })

export type CategoryFormInput = z.input<typeof categorySchema>
export type CategoryFormValues = z.output<typeof categorySchema>

export const CATEGORY_FIELDS = ["name", "description", "scope", "customer_id", "parent_id"] as const

/** Errores de negocio del backend que corresponden a un campo del formulario. */
export const CATEGORY_CODE_FIELDS = {
  category_name_already_exists: "name",
  category_cycle: "parent_id",
  category_scope_mismatch: "parent_id",
  category_too_deep: "parent_id",
  parent_category_inactive: "parent_id",
  customer_scope_violation: "customer_id",
  customer_inactive: "customer_id",
} as const
