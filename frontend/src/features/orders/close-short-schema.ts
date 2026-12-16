import { z } from "zod"

import { normalizeQuantity, quantityError, requiresIntegerQuantity } from "@/lib/quantity"
import { requiredText } from "@/lib/zod-helpers"
import { TRACKING_TYPES, UNITS_OF_MEASURE } from "@/types/products"
import type { CloseShortBody, Order } from "@/types/orders"
import { unreservedQuantity } from "@/features/orders/order-quantities"

export const closeShortSchema = z
  .object({
    reason: requiredText(500, "Ingresá el motivo."),
    /** Cerrar todo lo pendiente sin reservar (no se envían líneas). */
    all: z.boolean(),
    lines: z.array(
      z.object({
        line_id: z.string(),
        max: z.number(),
        unit_of_measure: z.enum(UNITS_OF_MEASURE),
        tracking_type: z.enum(TRACKING_TYPES),
        quantity: z.string().transform(normalizeQuantity),
      })
    ),
  })
  .superRefine((values, ctx) => {
    if (values.all) return
    values.lines.forEach((line, index) => {
      if (line.quantity === "" || Number(line.quantity) === 0) return
      const problem = quantityError(line.quantity, {
        integer: requiresIntegerQuantity(line.unit_of_measure, line.tracking_type),
        max: String(line.max),
      })
      if (problem) {
        ctx.addIssue({ code: "custom", path: ["lines", index, "quantity"], message: problem })
      }
    })
    if (!values.lines.some((line) => line.quantity !== "" && Number(line.quantity) > 0)) {
      ctx.addIssue({
        code: "custom",
        path: ["lines"],
        message: "Indicá la cantidad a cerrar en al menos una línea.",
      })
    }
  })

export type CloseShortInput = z.input<typeof closeShortSchema>
export type CloseShortValues = z.output<typeof closeShortSchema>

export function closeShortDefaults(order: Order): CloseShortInput {
  return {
    reason: "",
    all: true,
    lines: order.lines
      .filter((line) => unreservedQuantity(line) > 0)
      .map((line) => ({
        line_id: line.id,
        max: unreservedQuantity(line),
        unit_of_measure: line.unit_of_measure,
        tracking_type: line.tracking_type,
        quantity: "",
      })),
  }
}

export function toCloseShortBody(values: CloseShortValues): CloseShortBody {
  if (values.all) return { reason: values.reason }
  return {
    reason: values.reason,
    lines: values.lines
      .filter((line) => line.quantity !== "" && Number(line.quantity) > 0)
      .map((line) => ({ line_id: line.line_id, quantity: line.quantity })),
  }
}
