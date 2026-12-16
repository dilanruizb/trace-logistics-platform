import { z } from "zod"

export const loginSchema = z.object({
  email: z
    .string()
    .trim()
    .min(1, "Ingresá tu email.")
    .max(254, "El email es demasiado largo.")
    .pipe(z.email("Ingresá un email válido.")),
  password: z
    .string()
    .min(1, "Ingresá tu contraseña.")
    .max(128, "La contraseña es demasiado larga."),
})

export type LoginFormInput = z.input<typeof loginSchema>
export type LoginFormValues = z.output<typeof loginSchema>
