import { z } from "zod"

export const SECRET_ENV_PATTERN = /^[A-Z][A-Z0-9_]*$/

export const endpointSchema = (needsCustomer: boolean) =>
  z.object({
    customer_id: needsCustomer ? z.string().min(1, "Elegí el cliente.") : z.string(),
    name: z.string().trim().min(1, "Ingresá el nombre.").max(100, "Máximo 100 caracteres."),
    url: z
      .string()
      .trim()
      .min(1, "Ingresá la URL.")
      .refine((value) => {
        try {
          const url = new URL(value)
          return url.protocol === "https:" || url.protocol === "http:"
        } catch {
          return false
        }
      }, "Ingresá una URL válida (https://...)."),
    secret_env: z
      .string()
      .trim()
      .refine(
        (value) => value === "" || SECRET_ENV_PATTERN.test(value),
        "Solo mayúsculas, números y guion bajo (p. ej. WEBHOOK_SECRET_ACME)."
      ),
    event_types: z.array(z.string()).min(1, "Elegí al menos un evento."),
    is_active: z.boolean(),
  })

export type EndpointFormInput = z.input<ReturnType<typeof endpointSchema>>
export type EndpointFormValues = z.output<ReturnType<typeof endpointSchema>>
