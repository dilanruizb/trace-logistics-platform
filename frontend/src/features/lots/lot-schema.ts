import { z } from "zod"

import { optionalDate, optionalText } from "@/lib/zod-helpers"
import { LOT_STATUSES } from "@/types/lots"

interface LotSchemaOptions {
  /** Alta: exige producto y código. */
  creating: boolean
  /** El producto exige fecha de vencimiento. */
  requiresExpiration: boolean
}

export function lotSchema({ creating, requiresExpiration }: LotSchemaOptions) {
  return z
    .object({
      product_id: z.string(),
      lot_code: z.string().trim().max(64, "Máximo 64 caracteres."),
      manufactured_on: optionalDate(),
      expires_on: optionalDate(),
      status: z.enum(LOT_STATUSES),
      notes: optionalText(1000),
    })
    .superRefine((values, ctx) => {
      if (creating && values.product_id === "") {
        ctx.addIssue({ code: "custom", path: ["product_id"], message: "Elegí el producto." })
      }
      if (creating && values.lot_code === "") {
        ctx.addIssue({ code: "custom", path: ["lot_code"], message: "Ingresá el código de lote." })
      }
      if (requiresExpiration && values.expires_on === null) {
        ctx.addIssue({
          code: "custom",
          path: ["expires_on"],
          message: "El producto exige fecha de vencimiento.",
        })
      }
      if (
        values.manufactured_on &&
        values.expires_on &&
        values.expires_on < values.manufactured_on
      ) {
        ctx.addIssue({
          code: "custom",
          path: ["expires_on"],
          message: "El vencimiento no puede ser anterior a la fecha de fabricación.",
        })
      }
    })
}

export type LotFormInput = z.input<ReturnType<typeof lotSchema>>
export type LotFormValues = z.output<ReturnType<typeof lotSchema>>

export const LOT_FIELDS = [
  "product_id",
  "lot_code",
  "manufactured_on",
  "expires_on",
  "status",
  "notes",
] as const

export const LOT_CODE_FIELDS = {
  lot_already_exists: "lot_code",
  product_not_lot_tracked: "product_id",
  product_inactive: "product_id",
} as const
