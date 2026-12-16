import { z } from "zod"

import { normalizeQuantity, quantityError, requiresIntegerQuantity } from "@/lib/quantity"
import { optionalText } from "@/lib/zod-helpers"
import { DIFFERENCE_REASONS, type PickConfirmBody, type PickingLine } from "@/types/picking"

/**
 * Confirmación de una línea de picking: se recoge de 0 a lo indicado; si es menos, el motivo de
 * la diferencia es obligatorio. Las series y las unidades discretas (unidad, caja, pack, pallet)
 * se recogen enteras.
 */
export function pickSchema(
  line: Pick<PickingLine, "quantity_to_pick" | "serial_id" | "unit_of_measure">
) {
  return z
    .object({
      picked_quantity: z.string().transform(normalizeQuantity),
      difference_reason: z.union([z.enum(DIFFERENCE_REASONS), z.literal("")]),
      difference_notes: optionalText(500),
    })
    .superRefine((values, ctx) => {
      const problem = quantityError(values.picked_quantity, {
        allowZero: true,
        integer: line.serial_id !== null || requiresIntegerQuantity(line.unit_of_measure, null),
        max: line.quantity_to_pick,
      })
      if (problem) {
        ctx.addIssue({ code: "custom", path: ["picked_quantity"], message: problem })
        return
      }
      if (isShort(values.picked_quantity, line.quantity_to_pick) && !values.difference_reason) {
        ctx.addIssue({
          code: "custom",
          path: ["difference_reason"],
          message: "Indicá el motivo de la diferencia.",
        })
      }
    })
}

export type PickFormInput = z.input<ReturnType<typeof pickSchema>>
export type PickFormValues = z.output<ReturnType<typeof pickSchema>>

/** Se recoge menos de lo indicado. */
export function isShort(picked: string, toPick: string): boolean {
  const value = Number(normalizeQuantity(picked))
  return Number.isFinite(value) && picked.trim() !== "" && value < Number(toPick)
}

export function pickDefaults(line: Pick<PickingLine, "quantity_to_pick">): PickFormInput {
  return {
    picked_quantity: String(Number(line.quantity_to_pick)),
    difference_reason: "",
    difference_notes: "",
  }
}

/** Cuerpo de la confirmación: el motivo y las notas solo viajan si hay diferencia. */
export function toPickBody(
  values: PickFormValues,
  line: Pick<PickingLine, "quantity_to_pick">
): PickConfirmBody {
  if (!isShort(values.picked_quantity, line.quantity_to_pick)) {
    return { picked_quantity: values.picked_quantity }
  }
  return {
    picked_quantity: values.picked_quantity,
    difference_reason: values.difference_reason || null,
    difference_notes: values.difference_notes,
  }
}

export const PICK_FIELDS = ["picked_quantity", "difference_reason", "difference_notes"] as const
