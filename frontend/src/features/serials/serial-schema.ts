import { z } from "zod"

import { optionalText } from "@/lib/zod-helpers"
import { SERIAL_STATUSES } from "@/types/serials"

export function serialSchema(creating: boolean) {
  return z
    .object({
      product_id: z.string(),
      serial_number: z.string().trim().max(128, "Máximo 128 caracteres."),
      status: z.enum(SERIAL_STATUSES),
      notes: optionalText(1000),
    })
    .superRefine((values, ctx) => {
      if (creating && values.product_id === "") {
        ctx.addIssue({ code: "custom", path: ["product_id"], message: "Elegí el producto." })
      }
      if (creating && values.serial_number === "") {
        ctx.addIssue({
          code: "custom",
          path: ["serial_number"],
          message: "Ingresá el número de serie.",
        })
      }
    })
}

export type SerialFormInput = z.input<ReturnType<typeof serialSchema>>
export type SerialFormValues = z.output<ReturnType<typeof serialSchema>>

export const SERIAL_FIELDS = ["product_id", "serial_number", "status", "notes"] as const

export const SERIAL_CODE_FIELDS = {
  serial_already_exists: "serial_number",
  product_not_serial_tracked: "product_id",
  product_inactive: "product_id",
} as const
