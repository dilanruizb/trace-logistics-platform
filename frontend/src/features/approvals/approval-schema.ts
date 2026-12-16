import { z } from "zod"

import {
  formatQuantity,
  normalizeQuantity,
  quantityError,
  requiresIntegerQuantity,
} from "@/lib/quantity"
import { optionalText } from "@/lib/zod-helpers"
import { TRACKING_TYPES, UNITS_OF_MEASURE } from "@/types/products"
import type { ApproveBody, OperationRequest } from "@/types/requests"

const lineSchema = z.object({
  line_id: z.string(),
  /** Cantidad pedida (tope de lo aprobado). No se envía. */
  requested: z.string(),
  unit_of_measure: z.enum(UNITS_OF_MEASURE),
  tracking_type: z.enum(TRACKING_TYPES),
  approved_quantity: z.string().transform(normalizeQuantity),
})

/**
 * Decisión de aprobación: cada cantidad aprobada va de 0 a la pedida (enteras según unidad o
 * serie) y no pueden quedar todas en 0 (para eso está rechazar).
 */
export const approvalSchema = z
  .object({
    notes: optionalText(1000),
    lines: z.array(lineSchema),
  })
  .superRefine((values, ctx) => {
    let anyPositive = false
    let anyProblem = false
    values.lines.forEach((line, index) => {
      let problem = quantityError(line.approved_quantity, {
        allowZero: true,
        integer: requiresIntegerQuantity(line.unit_of_measure, line.tracking_type),
      })
      if (!problem && Number(line.approved_quantity) > Number(line.requested)) {
        problem = `No puede superar lo pedido (${formatQuantity(line.requested)}).`
      }
      if (problem) {
        anyProblem = true
        ctx.addIssue({
          code: "custom",
          path: ["lines", index, "approved_quantity"],
          message: problem,
        })
      } else if (Number(line.approved_quantity) > 0) {
        anyPositive = true
      }
    })
    if (values.lines.length > 0 && !anyPositive && !anyProblem) {
      ctx.addIssue({
        code: "custom",
        path: ["lines"],
        message: "Aprobá al menos una cantidad mayor que 0, o rechazá la solicitud.",
      })
    }
  })

export type ApprovalFormInput = z.input<typeof approvalSchema>
export type ApprovalFormValues = z.output<typeof approvalSchema>

export function approvalDefaults(request: OperationRequest): ApprovalFormInput {
  return {
    notes: "",
    lines: request.lines.map((line) => ({
      line_id: line.id,
      requested: line.quantity,
      unit_of_measure: line.unit_of_measure,
      tracking_type: line.tracking_type,
      approved_quantity: String(Number(line.quantity)),
    })),
  }
}

/** Cuerpo de `POST /requests/{id}/approve`. */
export function toApproveBody(values: ApprovalFormValues): ApproveBody {
  return {
    notes: values.notes,
    lines: values.lines.map((line) => ({
      line_id: line.line_id,
      approved_quantity: line.approved_quantity,
    })),
  }
}

export const APPROVAL_FIELDS = ["notes", "lines", "lines.*.approved_quantity"] as const

/** Códigos de negocio de `POST /requests/{id}/approve` que corresponden a un campo. */
export const APPROVAL_CODE_FIELDS = {
  approved_exceeds_requested: "lines.*.approved_quantity",
  nothing_approved: "lines",
} as const
