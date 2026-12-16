import { z } from "zod"

import { isLotHoldRelease, STATUS_REASON_MAX, STATUS_REASON_MIN } from "@/features/lots/lot-status"
import { optionalDate, optionalText } from "@/lib/zod-helpers"
import { LOT_STATUSES, type LotStatus } from "@/types/lots"

interface LotSchemaOptions {
  /** Alta: exige producto y código. */
  creating: boolean
  /** El producto exige fecha de vencimiento. */
  requiresExpiration: boolean
  /** Estado actual del lote (edición): pasar a `ACTIVE` desde BLOCKED/QUARANTINE pide motivo. */
  currentStatus?: LotStatus
}

export function lotSchema({ creating, requiresExpiration, currentStatus }: LotSchemaOptions) {
  return z
    .object({
      product_id: z.string(),
      lot_code: z.string().trim().max(64, "Máximo 64 caracteres."),
      manufactured_on: optionalDate(),
      expires_on: optionalDate(),
      status: z.enum(LOT_STATUSES),
      notes: optionalText(1000),
      status_reason: z.string().trim(),
    })
    .superRefine((values, ctx) => {
      if (creating && values.product_id === "") {
        ctx.addIssue({ code: "custom", path: ["product_id"], message: "Elegí el producto." })
      }
      if (creating && values.lot_code === "") {
        ctx.addIssue({ code: "custom", path: ["lot_code"], message: "Ingresá el código de lote." })
      }
      if (currentStatus && isLotHoldRelease(currentStatus, values.status)) {
        const message = statusReasonError(values.status_reason)
        if (message) ctx.addIssue({ code: "custom", path: ["status_reason"], message })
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

/** Validación del motivo de una reactivación (`status_reason`, 5..500). */
export function statusReasonError(value: string): string | null {
  if (value === "") return "Ingresá el motivo de la reactivación."
  if (value.length < STATUS_REASON_MIN) {
    return `El motivo debe tener al menos ${STATUS_REASON_MIN} caracteres.`
  }
  if (value.length > STATUS_REASON_MAX) return `Máximo ${STATUS_REASON_MAX} caracteres.`
  return null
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
  "status_reason",
] as const

export const LOT_CODE_FIELDS = {
  lot_already_exists: "lot_code",
  product_not_lot_tracked: "product_id",
  product_inactive: "product_id",
} as const
