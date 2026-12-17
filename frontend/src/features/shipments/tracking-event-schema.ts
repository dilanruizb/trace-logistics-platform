import { z } from "zod"

import { optionalText } from "@/lib/zod-helpers"

export const trackingEventSchema = z
  .object({
    /** `""` = nota sin cambio de estado. */
    status: z.enum(["", "IN_TRANSIT", "OUT_FOR_DELIVERY"]),
    /** `datetime-local`; vacío = ahora. */
    occurred_at: z.string().trim(),
    location_text: optionalText(255),
    notes: optionalText(1000),
  })
  .superRefine((values, ctx) => {
    if (values.status === "" && !values.notes) {
      ctx.addIssue({ code: "custom", path: ["notes"], message: "Escribí la nota." })
    }
    if (values.occurred_at !== "") {
      const date = new Date(values.occurred_at)
      if (Number.isNaN(date.getTime())) {
        ctx.addIssue({ code: "custom", path: ["occurred_at"], message: "Fecha y hora inválidas." })
      } else if (date.getTime() > Date.now()) {
        ctx.addIssue({
          code: "custom",
          path: ["occurred_at"],
          message: "El evento no puede ser futuro.",
        })
      }
    }
  })

export type TrackingEventInput = z.input<typeof trackingEventSchema>
export type TrackingEventValues = z.output<typeof trackingEventSchema>

export function toTrackingEventBody(values: TrackingEventValues) {
  return {
    status: values.status === "" ? null : values.status,
    occurred_at: values.occurred_at === "" ? null : new Date(values.occurred_at).toISOString(),
    location_text: values.location_text,
    notes: values.notes,
  }
}
