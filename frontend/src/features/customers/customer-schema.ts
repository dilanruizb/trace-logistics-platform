import { z } from "zod"

import { optionalEmail, optionalText, requiredText } from "@/lib/zod-helpers"

export const customerSchema = z.object({
  business_name: requiredText(200, "Ingresá la razón social."),
  tax_identifier: z
    .string()
    .trim()
    .min(1, "Ingresá el identificador fiscal.")
    .max(32, "Máximo 32 caracteres.")
    .regex(/^[0-9A-Za-z.\- ]+$/, "Identificador fiscal inválido."),
  trade_name: optionalText(200),
  email: optionalEmail(),
  phone: optionalText(40),
  address: optionalText(300),
  city: optionalText(120),
  province: optionalText(120),
  country_code: z
    .string()
    .trim()
    .regex(/^[A-Za-z]{2}$/, "Usá el código ISO de 2 letras (p. ej. AR).")
    .transform((value) => value.toUpperCase()),
  notes: optionalText(1000),
})

export type CustomerFormInput = z.input<typeof customerSchema>
export type CustomerFormValues = z.output<typeof customerSchema>

export const CUSTOMER_FIELDS = [
  "business_name",
  "tax_identifier",
  "trade_name",
  "email",
  "phone",
  "address",
  "city",
  "province",
  "country_code",
  "notes",
] as const

export const contactSchema = z.object({
  full_name: requiredText(200, "Ingresá el nombre del contacto."),
  position: optionalText(120),
  email: optionalEmail(),
  phone: optionalText(40),
  is_primary: z.boolean(),
  notes: optionalText(1000),
})

export type ContactFormInput = z.input<typeof contactSchema>
export type ContactFormValues = z.output<typeof contactSchema>

export const CONTACT_FIELDS = [
  "full_name",
  "position",
  "email",
  "phone",
  "is_primary",
  "notes",
] as const
