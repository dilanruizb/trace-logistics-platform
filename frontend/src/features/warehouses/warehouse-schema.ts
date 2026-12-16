import { z } from "zod"

import { optionalText, requiredText } from "@/lib/zod-helpers"

export const WAREHOUSE_CODE_PATTERN = /^[A-Z0-9][A-Z0-9_-]{1,19}$/

export function warehouseSchema(creating: boolean) {
  return z
    .object({
      code: z
        .string()
        .trim()
        .transform((value) => value.toUpperCase()),
      name: requiredText(120, "Ingresá el nombre del depósito."),
      address: optionalText(255),
      city: optionalText(120),
      province: optionalText(120),
      country_code: z
        .string()
        .trim()
        .transform((value) => value.toUpperCase())
        .refine((value) => /^[A-Z]{2}$/.test(value), "Código de país de 2 letras (p. ej. AR)."),
      default_receiving_location_id: z.string().transform((value) => (value === "" ? null : value)),
      settings_notes: optionalText(1000),
    })
    .superRefine((values, ctx) => {
      if (!creating) return
      if (values.code === "") {
        ctx.addIssue({ code: "custom", path: ["code"], message: "Ingresá el código." })
      } else if (!WAREHOUSE_CODE_PATTERN.test(values.code)) {
        ctx.addIssue({
          code: "custom",
          path: ["code"],
          message: "De 2 a 20 caracteres: letras, números, guion o guion bajo.",
        })
      }
    })
}

export type WarehouseFormInput = z.input<ReturnType<typeof warehouseSchema>>
export type WarehouseFormValues = z.output<ReturnType<typeof warehouseSchema>>

export const WAREHOUSE_FIELDS = [
  "code",
  "name",
  "address",
  "city",
  "province",
  "country_code",
  "default_receiving_location_id",
  "settings_notes",
] as const

export const WAREHOUSE_CODE_FIELDS = {
  warehouse_code_already_exists: "code",
  code_already_exists: "code",
  location_not_storable: "default_receiving_location_id",
} as const
