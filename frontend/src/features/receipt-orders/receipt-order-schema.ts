import { z } from "zod"

import { normalizeQuantity, quantityError, requiresIntegerQuantity } from "@/lib/quantity"
import { optionalDate, optionalText, requiredText } from "@/lib/zod-helpers"
import { TRACKING_TYPES, UNITS_OF_MEASURE } from "@/types/products"

const lineSchema = z.object({
  product_id: z.string(),
  /** Datos del producto elegido (solo para mostrar y validar; no se envían). */
  product_label: z.string(),
  unit_of_measure: z.union([z.enum(UNITS_OF_MEASURE), z.literal("")]),
  tracking_type: z.union([z.enum(TRACKING_TYPES), z.literal("")]),
  expected_quantity: z.string().transform(normalizeQuantity),
  notes: optionalText(500),
})

/** `requireCustomer`: el usuario interno debe elegir el cliente. */
export function receiptOrderSchema(requireCustomer: boolean) {
  return z
    .object({
      customer_id: z.string(),
      warehouse_id: z.string().min(1, "Elegí el depósito."),
      supplier_name: requiredText(200, "Ingresá el proveedor."),
      supplier_reference: optionalText(100),
      expected_date: optionalDate(),
      notes: optionalText(1000),
      lines: z.array(lineSchema).min(1, "Agregá al menos un producto."),
    })
    .superRefine((values, ctx) => {
      if (requireCustomer && values.customer_id === "") {
        ctx.addIssue({ code: "custom", path: ["customer_id"], message: "Elegí el cliente." })
      }
      const seen = new Set<string>()
      values.lines.forEach((line, index) => {
        if (line.product_id === "") {
          ctx.addIssue({
            code: "custom",
            path: ["lines", index, "product_id"],
            message: "Elegí el producto.",
          })
        } else if (seen.has(line.product_id)) {
          ctx.addIssue({
            code: "custom",
            path: ["lines", index, "product_id"],
            message: "El producto ya está en otra línea.",
          })
        }
        seen.add(line.product_id)
        const problem = quantityError(line.expected_quantity, {
          integer: requiresIntegerQuantity(
            line.unit_of_measure || null,
            line.tracking_type || null
          ),
        })
        if (problem) {
          ctx.addIssue({
            code: "custom",
            path: ["lines", index, "expected_quantity"],
            message: problem,
          })
        }
      })
    })
}

export type ReceiptOrderFormInput = z.input<ReturnType<typeof receiptOrderSchema>>
export type ReceiptOrderFormValues = z.output<ReturnType<typeof receiptOrderSchema>>

export const RECEIPT_ORDER_FIELDS = [
  "customer_id",
  "warehouse_id",
  "supplier_name",
  "supplier_reference",
  "expected_date",
  "notes",
  "lines",
  "lines.*.product_id",
  "lines.*.expected_quantity",
  "lines.*.notes",
] as const

export const RECEIPT_ORDER_CODE_FIELDS = {
  warehouse_inactive: "warehouse_id",
  customer_inactive: "customer_id",
  customer_scope_violation: "customer_id",
  duplicate_product: "lines",
} as const

export const receiptOrderHeaderSchema = z.object({
  supplier_name: requiredText(200, "Ingresá el proveedor."),
  supplier_reference: optionalText(100),
  expected_date: optionalDate(),
  notes: optionalText(1000),
})

export type ReceiptOrderHeaderInput = z.input<typeof receiptOrderHeaderSchema>
export type ReceiptOrderHeaderValues = z.output<typeof receiptOrderHeaderSchema>

export const RECEIPT_ORDER_HEADER_FIELDS = [
  "supplier_name",
  "supplier_reference",
  "expected_date",
  "notes",
] as const
