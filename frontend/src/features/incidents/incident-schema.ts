import { z } from "zod"

import { evidenceFileError } from "@/features/receipts/evidence-file"
import { optionalText, requiredText } from "@/lib/zod-helpers"
import {
  COMPENSATION_REFERENCE_TYPES,
  INCIDENT_PRIORITIES,
  INCIDENT_RELATED_TYPES,
  INCIDENT_RESULTS,
  type IncidentCreate,
  type IncidentPriority,
  type IncidentRelatedType,
} from "@/types/incidents"

/** Tolerancia al reloj del servidor: el backend admite hasta ahora + 30 s. */
export const FUTURE_TOLERANCE_MS = 30_000

const QUANTITY_PATTERN = /^\d{1,9}([.,]\d{1,3})?$/

/** `datetime-local` (`YYYY-MM-DDTHH:mm`) → ISO UTC, o `null` si vacío/ inválido. */
export function localToIso(value: string): string | null {
  if (!value) return null
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? null : date.toISOString()
}

/** Valor para `<input type="datetime-local">` a partir de una fecha. */
export function toLocalInput(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0")
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}

export function isRelatedType(value: string | null | undefined): value is IncidentRelatedType {
  return INCIDENT_RELATED_TYPES.includes(value as IncidentRelatedType)
}

export const incidentSchema = (needsCustomer: boolean, now: () => number = Date.now) =>
  z
    .object({
      type_id: z.string().min(1, "Elegí el tipo de incidencia."),
      customer_id: needsCustomer ? z.string().min(1, "Elegí el cliente.") : z.string(),
      warehouse_id: z.string(),
      title: requiredText(200, "Ingresá un título."),
      description: requiredText(4000, "Describí la incidencia."),
      priority: z.union([z.enum(INCIDENT_PRIORITIES), z.literal("")]),
      occurred_at: z.string().trim(),
      product_id: z.string(),
      lot_id: z.string(),
      serial_id: z.string(),
      quantity: z.string().trim(),
      assignee_id: z.string(),
    })
    .superRefine((value, ctx) => {
      if (value.occurred_at) {
        const date = new Date(value.occurred_at)
        if (Number.isNaN(date.getTime())) {
          ctx.addIssue({ code: "custom", path: ["occurred_at"], message: "Fecha inválida." })
        } else if (date.getTime() > now() + FUTURE_TOLERANCE_MS) {
          ctx.addIssue({
            code: "custom",
            path: ["occurred_at"],
            message: "La fecha no puede ser futura.",
          })
        }
      }
      if (value.quantity) {
        if (
          !QUANTITY_PATTERN.test(value.quantity) ||
          Number(value.quantity.replace(",", ".")) <= 0
        ) {
          ctx.addIssue({
            code: "custom",
            path: ["quantity"],
            message: "Ingresá una cantidad mayor que 0 (hasta 3 decimales).",
          })
        } else if (!value.product_id) {
          ctx.addIssue({
            code: "custom",
            path: ["quantity"],
            message: "La cantidad requiere elegir un producto.",
          })
        }
      }
      if ((value.lot_id || value.serial_id) && !value.product_id) {
        ctx.addIssue({
          code: "custom",
          path: [value.lot_id ? "lot_id" : "serial_id"],
          message: "El lote o la serie requieren elegir un producto.",
        })
      }
    })

export type IncidentFormInput = z.input<ReturnType<typeof incidentSchema>>
export type IncidentFormValues = z.output<ReturnType<typeof incidentSchema>>

export const INCIDENT_FIELDS = [
  "type_id",
  "customer_id",
  "warehouse_id",
  "title",
  "description",
  "priority",
  "occurred_at",
  "product_id",
  "lot_id",
  "serial_id",
  "quantity",
  "assignee_id",
] as const

/** Cuerpo de `POST /incidents`: omite los campos vacíos y normaliza la cantidad. */
export function toIncidentBody(
  values: IncidentFormValues,
  related: { type: IncidentRelatedType; id: string } | null,
  isExternal: boolean
): IncidentCreate {
  const body: IncidentCreate = {
    type_id: values.type_id,
    title: values.title,
    description: values.description,
  }
  // El backend fuerza el cliente de los usuarios de cliente: no se envía.
  if (!isExternal && values.customer_id) body.customer_id = values.customer_id
  if (!isExternal && values.warehouse_id) body.warehouse_id = values.warehouse_id
  if (values.priority) body.priority = values.priority as IncidentPriority
  const occurred = localToIso(values.occurred_at)
  if (occurred) body.occurred_at = occurred
  if (related) body.related = related
  if (values.product_id) body.product_id = values.product_id
  if (values.lot_id) body.lot_id = values.lot_id
  if (values.serial_id) body.serial_id = values.serial_id
  if (values.quantity) body.quantity = values.quantity.replace(",", ".")
  if (!isExternal && values.assignee_id) body.assignee_id = values.assignee_id
  return body
}

/** Valida una evidencia a adjuntar (tipo, extensión y tamaño). `null` si es válida. */
export function incidentEvidenceError(file: Pick<File, "name" | "type" | "size">): string | null {
  return evidenceFileError(file)
}

/** Tipo de evidencia sugerido según el archivo (PDF ⇒ documento). */
export function guessEvidenceType(file: Pick<File, "type">): "PHOTO" | "DOCUMENT" {
  return file.type === "application/pdf" ? "DOCUMENT" : "PHOTO"
}

// --- Acciones sobre la incidencia ------------------------------------------------------------

export const resolveSchema = z
  .object({
    cause: requiredText(2000, "Ingresá la causa."),
    corrective_action: requiredText(2000, "Ingresá la acción correctiva."),
    result: z.enum(INCIDENT_RESULTS, { error: "Elegí el resultado." }),
    notes: optionalText(2000),
    compensation_type: z.union([z.enum(COMPENSATION_REFERENCE_TYPES), z.literal("")]),
    compensation_id: z.string().trim(),
  })
  .superRefine((value, ctx) => {
    if (value.compensation_type && !value.compensation_id) {
      ctx.addIssue({
        code: "custom",
        path: ["compensation_id"],
        message: "Ingresá el identificador del registro de referencia.",
      })
    }
    if (!value.compensation_type && value.compensation_id) {
      ctx.addIssue({
        code: "custom",
        path: ["compensation_type"],
        message: "Elegí el tipo de registro de referencia.",
      })
    }
  })

export type ResolveFormInput = z.input<typeof resolveSchema>
export type ResolveFormValues = z.output<typeof resolveSchema>

export const assignSchema = z.object({
  assignee_id: z.string().min(1, "Elegí el responsable."),
  comment: optionalText(1000),
})
export type AssignFormInput = z.input<typeof assignSchema>
export type AssignFormValues = z.output<typeof assignSchema>

export const prioritySchema = z.object({
  priority: z.enum(INCIDENT_PRIORITIES, { error: "Elegí la prioridad." }),
  reason: requiredText(500, "Ingresá el motivo del cambio."),
})
export type PriorityFormInput = z.input<typeof prioritySchema>
export type PriorityFormValues = z.output<typeof prioritySchema>

export const commentSchema = z.object({
  body: requiredText(4000, "Escribí el comentario."),
  is_internal: z.boolean(),
})
export type CommentFormInput = z.input<typeof commentSchema>
export type CommentFormValues = z.output<typeof commentSchema>

export const incidentTypeSchema = (isCreate: boolean) =>
  z.object({
    code: isCreate
      ? z
          .string()
          .trim()
          .toUpperCase()
          .regex(
            /^[A-Z][A-Z0-9_]{2,39}$/,
            "Entre 3 y 40 caracteres: mayúsculas, números y guion bajo, empezando con una letra."
          )
      : z.string(),
    name: requiredText(100, "Ingresá el nombre."),
    description: optionalText(500),
    default_priority: z.enum(INCIDENT_PRIORITIES, { error: "Elegí la prioridad." }),
    requires_closure_approval: z.boolean(),
  })
export type IncidentTypeFormInput = z.input<ReturnType<typeof incidentTypeSchema>>
export type IncidentTypeFormValues = z.output<ReturnType<typeof incidentTypeSchema>>
