import { z } from "zod"

import { optionalText } from "@/lib/zod-helpers"
import { evidenceFileError } from "@/features/receipts/evidence-file"
import { round3, toNumber, todayIso } from "@/features/deliveries/delivery-rules"
import {
  DELIVERY_RESULTS,
  FAILURE_REASONS,
  type AttemptData,
  type AttemptEvidenceFile,
} from "@/types/deliveries"

const QUANTITY_PATTERN = /^\d{1,9}([.,]\d{1,3})?$/

const optionalCoordinate = (min: number, max: number, label: string) =>
  z
    .string()
    .trim()
    .refine((value) => {
      if (value === "") return true
      const number = Number(value.replace(",", "."))
      return Number.isFinite(number) && number >= min && number <= max
    }, `${label} fuera de rango (${min} a ${max}).`)

export const attemptSchema = z
  .object({
    result: z.enum(DELIVERY_RESULTS),
    receiver_name: optionalText(150),
    receiver_document: optionalText(50),
    receiver_relationship: optionalText(100),
    failure_reason: z.union([z.enum(FAILURE_REASONS), z.literal("")]),
    notes: optionalText(1000),
    location_text: optionalText(255),
    latitude: optionalCoordinate(-90, 90, "La latitud"),
    longitude: optionalCoordinate(-180, 180, "La longitud"),
    /** Solo se usa con `PARTIAL`: cantidad entregada por ítem de paquete. */
    items: z.array(
      z.object({
        shipment_item_id: z.string(),
        pending: z.string(),
        quantity: z.string().trim(),
      })
    ),
  })
  .superRefine((value, ctx) => {
    if (value.result !== "FAILED" && !value.receiver_name) {
      ctx.addIssue({
        code: "custom",
        path: ["receiver_name"],
        message: "Ingresá quién recibió la mercadería.",
      })
    }
    if (value.result !== "DELIVERED" && value.failure_reason === "") {
      ctx.addIssue({
        code: "custom",
        path: ["failure_reason"],
        message: "Elegí el motivo.",
      })
    }
    if ((value.latitude === "") !== (value.longitude === "")) {
      ctx.addIssue({
        code: "custom",
        path: [value.latitude === "" ? "latitude" : "longitude"],
        message: "Informá latitud y longitud juntas, o ninguna.",
      })
    }
    if (value.result !== "PARTIAL") return
    let sum = 0
    let pendingTotal = 0
    value.items.forEach((item, index) => {
      const pending = toNumber(item.pending)
      pendingTotal += pending
      if (item.quantity === "") return
      if (!QUANTITY_PATTERN.test(item.quantity)) {
        ctx.addIssue({
          code: "custom",
          path: ["items", index, "quantity"],
          message: "Ingresá un número (hasta 3 decimales).",
        })
        return
      }
      const quantity = toNumber(item.quantity)
      if (quantity > pending) {
        ctx.addIssue({
          code: "custom",
          path: ["items", index, "quantity"],
          message: `No puede superar lo pendiente (${pending}).`,
        })
        return
      }
      sum += quantity
    })
    sum = round3(sum)
    pendingTotal = round3(pendingTotal)
    if (sum <= 0) {
      ctx.addIssue({
        code: "custom",
        path: ["items"],
        message:
          "Una entrega parcial tiene que entregar algo: cargá al menos una cantidad mayor que 0.",
      })
    } else if (sum >= pendingTotal) {
      ctx.addIssue({
        code: "custom",
        path: ["items"],
        message: "Si se entrega todo lo pendiente, el resultado es «Entregado», no parcial.",
      })
    }
  })

export type AttemptInput = z.input<typeof attemptSchema>
export type AttemptValues = z.output<typeof attemptSchema>

/**
 * Evidencia obligatoria para `DELIVERED`/`PARTIAL`: al menos una firma o foto (el backend responde
 * 422 `evidence_required` si falta). Devuelve el error o `null`.
 */
export function evidenceRequirementError(
  result: AttemptValues["result"],
  evidences: readonly Pick<AttemptEvidenceFile, "meta">[]
): string | null {
  if (result === "FAILED") return null
  const valid = evidences.some(
    (evidence) =>
      evidence.meta.evidence_type === "SIGNATURE" || evidence.meta.evidence_type === "PHOTO"
  )
  return valid ? null : "Adjuntá al menos una foto o la firma del receptor."
}

/** Valida los archivos adjuntos (tipo, extensión y tamaño). */
export function evidenceFilesError(files: readonly Pick<File, "name" | "type" | "size">[]) {
  for (const file of files) {
    const problem = evidenceFileError(file)
    if (problem) return `${file.name}: ${problem}`
  }
  return null
}

/** Cuerpo `data` (sin `evidences`) del intento a partir de los valores validados del formulario. */
export function buildAttemptData(values: AttemptValues): Omit<AttemptData, "evidences"> {
  const data: Omit<AttemptData, "evidences"> = { result: values.result }
  if (values.result !== "FAILED") {
    data.receiver_name = values.receiver_name
    data.receiver_document = values.receiver_document
    data.receiver_relationship = values.receiver_relationship
  }
  if (values.result !== "DELIVERED") data.failure_reason = values.failure_reason || null
  if (values.notes) data.notes = values.notes
  if (values.location_text) data.declared_location_text = values.location_text
  if (values.latitude !== "" && values.longitude !== "") {
    data.declared_latitude = Number(values.latitude.replace(",", "."))
    data.declared_longitude = Number(values.longitude.replace(",", "."))
  }
  if (values.result === "PARTIAL") {
    data.items = values.items
      .filter((item) => toNumber(item.quantity) > 0)
      .map((item) => ({
        shipment_item_id: item.shipment_item_id,
        delivered_quantity: String(toNumber(item.quantity)),
      }))
  }
  return data
}

export const rescheduleSchema = z.object({
  scheduled_for: z
    .string()
    .trim()
    .min(1, "Elegí la fecha de la nueva entrega.")
    .refine((value) => /^\d{4}-\d{2}-\d{2}$/.test(value), "Fecha inválida.")
    .refine((value) => value >= todayIso(), "La fecha no puede ser anterior a hoy."),
  reason: optionalText(500),
})
export type RescheduleInput = z.input<typeof rescheduleSchema>
export type RescheduleValues = z.output<typeof rescheduleSchema>
