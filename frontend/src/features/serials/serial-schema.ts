import { z } from "zod"

import { statusReasonError } from "@/features/lots/lot-schema"
import { isSerialHoldRelease } from "@/features/serials/serial-status"
import { optionalText } from "@/lib/zod-helpers"
import { SERIAL_STATUSES, type SerialStatus } from "@/types/serials"

/**
 * `creating`: alta (exige producto y número). `currentStatus`: estado actual en la edición; pasar
 * de `BLOCKED` a `ACTIVE` pide motivo.
 */
export function serialSchema(creating: boolean, currentStatus?: SerialStatus) {
  return z
    .object({
      product_id: z.string(),
      serial_number: z.string().trim().max(128, "Máximo 128 caracteres."),
      status: z.enum(SERIAL_STATUSES),
      notes: optionalText(1000),
      status_reason: z.string().trim(),
    })
    .superRefine((values, ctx) => {
      if (creating && values.product_id === "") {
        ctx.addIssue({ code: "custom", path: ["product_id"], message: "Elegí el producto." })
      }
      if (currentStatus && isSerialHoldRelease(currentStatus, values.status)) {
        const message = statusReasonError(values.status_reason)
        if (message) ctx.addIssue({ code: "custom", path: ["status_reason"], message })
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

export const SERIAL_FIELDS = [
  "product_id",
  "serial_number",
  "status",
  "notes",
  "status_reason",
] as const

export const SERIAL_CODE_FIELDS = {
  serial_already_exists: "serial_number",
  product_not_serial_tracked: "product_id",
  product_inactive: "product_id",
} as const
