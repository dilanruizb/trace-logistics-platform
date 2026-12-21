import { z } from "zod"

export const ROLE_NAME_PATTERN = /^[A-Z][A-Z0-9_]*$/

export const roleSchema = z.object({
  name: z
    .string()
    .trim()
    .min(1, "Ingresá el nombre del rol.")
    .max(50, "Máximo 50 caracteres.")
    .regex(ROLE_NAME_PATTERN, "Usá mayúsculas, números y guion bajo (ej. JEFE_DEPOSITO)."),
  description: z.string().trim().max(255, "Máximo 255 caracteres."),
  permission_codes: z.array(z.string()),
})

export type RoleFormValues = z.infer<typeof roleSchema>
