import { z } from "zod"

import type { DiscrepancyResolution, DiscrepancyType } from "@/types/discrepancies"

/** Resoluciones con mercadería retenida (sobrantes, dañados y no esperados). */
const HELD_RESOLUTIONS: readonly DiscrepancyResolution[] = [
  "RELEASE_TO_AVAILABLE",
  "KEEP_BLOCKED",
  "RETURN_TO_SUPPLIER",
  "WRITE_OFF",
]

/** Resoluciones válidas según el tipo: un faltante solo se acepta. */
export function resolutionsFor(type: DiscrepancyType): readonly DiscrepancyResolution[] {
  return type === "SHORTAGE" ? ["ACCEPT_SHORTAGE"] : HELD_RESOLUTIONS
}

export function resolveSchema(type: DiscrepancyType) {
  const allowed = resolutionsFor(type)
  return z.object({
    resolution: z
      .string()
      .refine((value) => value !== "", "Elegí la resolución.")
      .refine(
        (value) => value === "" || (allowed as readonly string[]).includes(value),
        "La resolución no corresponde al tipo de discrepancia."
      )
      .transform((value) => value as DiscrepancyResolution),
    notes: z
      .string()
      .trim()
      .min(5, "Las observaciones deben tener al menos 5 caracteres.")
      .max(500, "Máximo 500 caracteres."),
  })
}

export type ResolveFormInput = z.input<ReturnType<typeof resolveSchema>>
export type ResolveFormValues = z.output<ReturnType<typeof resolveSchema>>

export const RESOLVE_FIELDS = ["resolution", "notes"] as const

export const RESOLVE_CODE_FIELDS = {
  invalid_resolution: "resolution",
  discrepancy_resolution_invalid: "resolution",
} as const
