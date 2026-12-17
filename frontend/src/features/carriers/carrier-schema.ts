import { z } from "zod"

import { optionalEmail, optionalText, requiredText } from "@/lib/zod-helpers"
import { INTEGRATION_TYPES, SERVICE_TYPES } from "@/types/shipments"

/** `^[A-Z0-9][A-Z0-9_-]{1,19}$` (contrato). */
export const CARRIER_CODE_PATTERN = /^[A-Z0-9][A-Z0-9_-]{1,19}$/

const countryCode = z
  .string()
  .trim()
  .transform((value) => value.toUpperCase())
  .refine((value) => /^[A-Z]{2}$/.test(value), "Código de país de 2 letras (p. ej. AR).")

export function carrierSchema(creating: boolean) {
  return z
    .object({
      code: z
        .string()
        .trim()
        .transform((value) => value.toUpperCase()),
      name: requiredText(200, "Ingresá la razón social."),
      trade_name: optionalText(200),
      tax_id: optionalText(30),
      email: optionalEmail(),
      phone: optionalText(50),
      address: optionalText(300),
      city: optionalText(100),
      province: optionalText(100),
      country_code: countryCode,
      website: optionalText(300),
      notes: optionalText(1000),
      integration_type: z.enum(INTEGRATION_TYPES),
      tracking_url_template: optionalText(500),
    })
    .superRefine((values, ctx) => {
      if (creating) {
        if (values.code === "") {
          ctx.addIssue({ code: "custom", path: ["code"], message: "Ingresá el código." })
        } else if (!CARRIER_CODE_PATTERN.test(values.code)) {
          ctx.addIssue({
            code: "custom",
            path: ["code"],
            message: "De 2 a 20 caracteres: letras, números, guion o guion bajo.",
          })
        }
      }
      const template = values.tracking_url_template
      if (template) {
        if (!template.includes("{tracking}")) {
          ctx.addIssue({
            code: "custom",
            path: ["tracking_url_template"],
            message: "Incluí {tracking} donde va el código de seguimiento.",
          })
        } else if (!/^https?:\/\//i.test(template)) {
          ctx.addIssue({
            code: "custom",
            path: ["tracking_url_template"],
            message: "La URL tiene que empezar con http:// o https://.",
          })
        }
      }
    })
}

export type CarrierFormInput = z.input<ReturnType<typeof carrierSchema>>
export type CarrierFormValues = z.output<ReturnType<typeof carrierSchema>>

export const CARRIER_FIELDS = [
  "code",
  "name",
  "trade_name",
  "tax_id",
  "email",
  "phone",
  "address",
  "city",
  "province",
  "country_code",
  "website",
  "notes",
  "integration_type",
  "tracking_url_template",
] as const

export const CARRIER_CODE_FIELDS = { carrier_code_already_exists: "code" } as const

// --- Servicios ---------------------------------------------------------------------------------

export function serviceSchema(creating: boolean) {
  return z
    .object({
      code: z
        .string()
        .trim()
        .transform((value) => value.toUpperCase()),
      name: requiredText(120, "Ingresá el nombre del servicio."),
      service_type: z.enum(SERVICE_TYPES),
      max_weight_kg: z
        .string()
        .trim()
        .transform((value) => value.replace(",", "."))
        .refine(
          (value) => value === "" || (/^\d{1,9}(\.\d{1,3})?$/.test(value) && Number(value) > 0),
          "Ingresá un peso mayor que 0 (hasta 3 decimales)."
        )
        .transform((value) => (value === "" ? null : value)),
      max_packages: z
        .string()
        .trim()
        .refine(
          (value) => value === "" || (/^\d{1,5}$/.test(value) && Number(value) > 0),
          "Ingresá un entero mayor que 0."
        )
        .transform((value) => (value === "" ? null : Number(value))),
    })
    .superRefine((values, ctx) => {
      if (creating && !CARRIER_CODE_PATTERN.test(values.code)) {
        ctx.addIssue({
          code: "custom",
          path: ["code"],
          message: "De 2 a 20 caracteres: letras, números, guion o guion bajo.",
        })
      }
    })
}

export type ServiceFormInput = z.input<ReturnType<typeof serviceSchema>>
export type ServiceFormValues = z.output<ReturnType<typeof serviceSchema>>

// --- Contactos ---------------------------------------------------------------------------------

export const contactSchema = z.object({
  name: requiredText(200, "Ingresá el nombre del contacto."),
  role: optionalText(100),
  email: optionalEmail(),
  phone: optionalText(50),
  is_primary: z.boolean(),
})
export type ContactFormInput = z.input<typeof contactSchema>
export type ContactFormValues = z.output<typeof contactSchema>

// --- Cobertura ---------------------------------------------------------------------------------

export const coverageRowSchema = z
  .object({
    country_code: countryCode,
    province: optionalText(100),
    postal_code_from: optionalText(20),
    postal_code_to: optionalText(20),
    service_id: z.string().transform((value) => (value === "" ? null : value)),
  })
  .superRefine((row, ctx) => {
    if (row.postal_code_from && row.postal_code_to && row.postal_code_from > row.postal_code_to) {
      ctx.addIssue({
        code: "custom",
        path: ["postal_code_to"],
        message: "El código postal final no puede ser menor que el inicial.",
      })
    }
    if ((row.postal_code_from === null) !== (row.postal_code_to === null)) {
      ctx.addIssue({
        code: "custom",
        path: [row.postal_code_from === null ? "postal_code_from" : "postal_code_to"],
        message: "Completá el rango de códigos postales o dejá ambos vacíos.",
      })
    }
  })

export const coverageSchema = z.object({ rows: z.array(coverageRowSchema) })
export type CoverageFormInput = z.input<typeof coverageSchema>
export type CoverageFormValues = z.output<typeof coverageSchema>
