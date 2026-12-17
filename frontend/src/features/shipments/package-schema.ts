import { z } from "zod"

import { normalizeQuantity, quantityError } from "@/lib/quantity"
import { PACKAGE_TYPES } from "@/types/shipments"

function positiveDecimal(max: number, places: number, label: string, required: boolean) {
  const pattern = new RegExp(`^\\d{1,${max}}(\\.\\d{1,${places}})?$`)
  return z
    .string()
    .trim()
    .transform((value) => value.replace(",", "."))
    .refine((value) => (!required && value === "") || value !== "", `Ingresá ${label}.`)
    .refine(
      (value) => value === "" || (pattern.test(value) && Number(value) > 0),
      `${label.charAt(0).toUpperCase()}${label.slice(1)} tiene que ser un número mayor que 0 (hasta ${places} decimales).`
    )
}

export const packageItemSchema = z.object({
  order_line_id: z.string().min(1, "Elegí la línea del pedido."),
  lot_id: z.string(),
  serial_id: z.string(),
  quantity: z.string().transform(normalizeQuantity),
  /** Datos de la línea para validar (no se envían). */
  tracking_type: z.enum(["NONE", "LOT", "SERIAL"]),
  integer: z.boolean(),
  packable: z.number().nullable(),
})

export const packageSchema = z
  .object({
    package_type: z.enum(PACKAGE_TYPES),
    weight_kg: positiveDecimal(9, 3, "el peso", true),
    length_cm: positiveDecimal(6, 2, "el largo", false),
    width_cm: positiveDecimal(6, 2, "el ancho", false),
    height_cm: positiveDecimal(6, 2, "el alto", false),
    label: z
      .string()
      .trim()
      .max(100, "Máximo 100 caracteres.")
      .transform((v) => (v === "" ? null : v)),
    items: z.array(packageItemSchema).min(1, "Agregá al menos un ítem."),
  })
  .superRefine((values, ctx) => {
    // Largo, ancho y alto van juntos (el volumen se calcula con los tres).
    const dims = [values.length_cm, values.width_cm, values.height_cm]
    const filled = dims.filter((d) => d !== "").length
    if (filled > 0 && filled < 3) {
      for (const [i, key] of (["length_cm", "width_cm", "height_cm"] as const).entries()) {
        if (dims[i] === "") {
          ctx.addIssue({
            code: "custom",
            path: [key],
            message: "Completá las tres dimensiones o ninguna.",
          })
        }
      }
    }
    values.items.forEach((item, index) => {
      const path = ["items", index]
      if (item.tracking_type === "LOT" && item.lot_id === "") {
        ctx.addIssue({ code: "custom", path: [...path, "lot_id"], message: "Elegí el lote." })
      }
      if (item.tracking_type === "SERIAL" && item.serial_id === "") {
        ctx.addIssue({ code: "custom", path: [...path, "serial_id"], message: "Elegí la serie." })
      }
      const error = quantityError(item.quantity, {
        integer: item.integer,
        max:
          item.tracking_type === "SERIAL"
            ? "1"
            : item.packable !== null
              ? String(item.packable)
              : null,
      })
      if (error) ctx.addIssue({ code: "custom", path: [...path, "quantity"], message: error })
    })
    const serials = values.items.map((item) => item.serial_id).filter((id) => id !== "")
    if (new Set(serials).size !== serials.length) {
      ctx.addIssue({
        code: "custom",
        path: ["items"],
        message: "No repitas la misma serie en el paquete.",
      })
    }
  })

export type PackageFormInput = z.input<typeof packageSchema>
export type PackageFormValues = z.output<typeof packageSchema>

export const PACKAGE_FIELDS = [
  "package_type",
  "weight_kg",
  "length_cm",
  "width_cm",
  "height_cm",
  "label",
  "items",
  "items.*.order_line_id",
  "items.*.lot_id",
  "items.*.serial_id",
  "items.*.quantity",
] as const

export const PACKAGE_CODE_FIELDS = {
  service_weight_exceeded: "weight_kg",
  quantity_exceeds_packable: "items.*.quantity",
  stock_not_at_dispatch: "items.*.lot_id",
} as const

/** Cuerpo de `POST/PATCH /shipments/{id}/packages` a partir del formulario validado. */
export function toPackageBody(values: PackageFormValues) {
  return {
    package_type: values.package_type,
    weight_kg: values.weight_kg,
    length_cm: values.length_cm === "" ? null : values.length_cm,
    width_cm: values.width_cm === "" ? null : values.width_cm,
    height_cm: values.height_cm === "" ? null : values.height_cm,
    label: values.label,
    items: values.items.map((item) => ({
      order_line_id: item.order_line_id,
      lot_id: item.lot_id === "" ? null : item.lot_id,
      serial_id: item.serial_id === "" ? null : item.serial_id,
      quantity: item.quantity,
    })),
  }
}
