import { z } from "zod"

import { barcodeError } from "@/features/identifiers/check-digit"
import { optionalText } from "@/lib/zod-helpers"
import { BARCODE_FORMATS, IDENTIFIER_TYPES, type BarcodeFormat } from "@/types/identifiers"

export const identifierSchema = z
  .object({
    identifier_type: z.enum(IDENTIFIER_TYPES),
    barcode_format: z.union([z.enum(BARCODE_FORMATS), z.literal("")]),
    value: z.string().trim().max(128, "Máximo 128 caracteres."),
    is_primary: z.boolean(),
    notes: optionalText(500),
  })
  .superRefine((values, ctx) => {
    if (values.identifier_type !== "BARCODE") return
    if (values.barcode_format === "") {
      ctx.addIssue({ code: "custom", path: ["barcode_format"], message: "Elegí el formato." })
      return
    }
    if (values.value === "") {
      ctx.addIssue({ code: "custom", path: ["value"], message: "Ingresá el código de barras." })
      return
    }
    const error = barcodeError(values.barcode_format as BarcodeFormat, values.value)
    if (error) ctx.addIssue({ code: "custom", path: ["value"], message: error })
  })

export type IdentifierFormInput = z.input<typeof identifierSchema>
export type IdentifierFormValues = z.output<typeof identifierSchema>

export const IDENTIFIER_FIELDS = [
  "identifier_type",
  "barcode_format",
  "value",
  "is_primary",
  "notes",
] as const

export const IDENTIFIER_CODE_FIELDS = {
  identifier_already_exists: "value",
  invalid_check_digit: "value",
} as const
