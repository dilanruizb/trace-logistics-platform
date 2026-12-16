import { z } from "zod"

import { optionalPositiveDecimal, optionalText, requiredText } from "@/lib/zod-helpers"
import { TRACKING_TYPES, UNITS_OF_MEASURE } from "@/types/products"

/** `requireCustomer`: el usuario interno debe elegir el cliente propietario (solo en el alta). */
export function productSchema(requireCustomer: boolean) {
  return z
    .object({
      customer_id: z.string(),
      sku: requiredText(64, "Ingresá el SKU."),
      name: requiredText(200, "Ingresá el nombre del producto."),
      description: optionalText(2000),
      brand: optionalText(120),
      model: optionalText(120),
      category_id: z.string().transform((value) => (value === "" ? null : value)),
      internal_code: optionalText(64),
      unit_of_measure: z.enum(UNITS_OF_MEASURE, "Elegí la unidad de medida."),
      weight_kg: optionalPositiveDecimal(3, 9),
      length_cm: optionalPositiveDecimal(2, 8),
      width_cm: optionalPositiveDecimal(2, 8),
      height_cm: optionalPositiveDecimal(2, 8),
      volume_m3: optionalPositiveDecimal(6, 8),
      tracking_type: z.enum(TRACKING_TYPES),
      requires_expiration: z.boolean(),
    })
    .superRefine((values, ctx) => {
      if (requireCustomer && values.customer_id === "") {
        ctx.addIssue({
          code: "custom",
          path: ["customer_id"],
          message: "Elegí el cliente propietario.",
        })
      }
      if (values.requires_expiration && values.tracking_type !== "LOT") {
        ctx.addIssue({
          code: "custom",
          path: ["requires_expiration"],
          message: "El vencimiento obligatorio solo aplica a productos con seguimiento por lote.",
        })
      }
    })
}

export type ProductFormInput = z.input<ReturnType<typeof productSchema>>
export type ProductFormValues = z.output<ReturnType<typeof productSchema>>

export const PRODUCT_FIELDS = [
  "customer_id",
  "sku",
  "name",
  "description",
  "brand",
  "model",
  "category_id",
  "internal_code",
  "unit_of_measure",
  "weight_kg",
  "length_cm",
  "width_cm",
  "height_cm",
  "volume_m3",
  "tracking_type",
  "requires_expiration",
] as const

export const PRODUCT_CODE_FIELDS = {
  sku_already_exists: "sku",
  internal_code_already_exists: "internal_code",
  category_scope_mismatch: "category_id",
  category_inactive: "category_id",
  tracking_type_locked: "tracking_type",
  customer_inactive: "customer_id",
  customer_scope_violation: "customer_id",
} as const

/** Volumen en m³ calculado como el backend (`l*w*h/1e6`), o `null` si falta alguna dimensión. */
export function computeVolume(
  length: string | null | undefined,
  width: string | null | undefined,
  height: string | null | undefined
): number | null {
  const values = [length, width, height].map((value) =>
    value === null || value === undefined || value.trim() === ""
      ? Number.NaN
      : Number(value.replace(",", "."))
  )
  if (values.some((value) => !Number.isFinite(value) || value <= 0)) return null
  return (values[0] * values[1] * values[2]) / 1e6
}

export const transferSchema = z.object({
  target_customer_id: z.string().min(1, "Elegí el cliente destino."),
  reason: z
    .string()
    .trim()
    .min(10, "El motivo debe tener al menos 10 caracteres.")
    .max(500, "Máximo 500 caracteres."),
  category_id: z.string().transform((value) => (value === "" ? null : value)),
})

export type TransferFormInput = z.input<typeof transferSchema>
export type TransferFormValues = z.output<typeof transferSchema>

export const TRANSFER_FIELDS = ["target_customer_id", "reason", "category_id"] as const

export const TRANSFER_CODE_FIELDS = {
  same_owner: "target_customer_id",
  customer_inactive: "target_customer_id",
  customer_scope_violation: "target_customer_id",
  category_scope_mismatch: "category_id",
  category_inactive: "category_id",
} as const
