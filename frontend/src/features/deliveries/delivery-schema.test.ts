import { describe, expect, it } from "vitest"

import {
  attemptSchema,
  buildAttemptData,
  evidenceFilesError,
  evidenceRequirementError,
  rescheduleSchema,
  type AttemptInput,
} from "@/features/deliveries/delivery-schema"
import {
  deliveryActions,
  totalDelivered,
  totalPending,
  todayIso,
} from "@/features/deliveries/delivery-rules"
import { makeDeliveryItem } from "@/test/delivery-fixtures"

function base(overrides: Partial<AttemptInput> = {}): AttemptInput {
  return {
    result: "DELIVERED",
    receiver_name: "María Gómez",
    receiver_document: "",
    receiver_relationship: "",
    failure_reason: "",
    notes: "",
    location_text: "",
    latitude: "",
    longitude: "",
    items: [
      { shipment_item_id: "si-1", pending: "10.000", quantity: "" },
      { shipment_item_id: "si-2", pending: "5.000", quantity: "" },
    ],
    ...overrides,
  }
}

function errorsOf(input: AttemptInput): Record<string, string> {
  const parsed = attemptSchema.safeParse(input)
  if (parsed.success) return {}
  return Object.fromEntries(parsed.error.issues.map((i) => [i.path.join("."), i.message]))
}

describe("attemptSchema", () => {
  it("DELIVERED exige el receptor y no pide motivo", () => {
    expect(errorsOf(base())).toEqual({})
    expect(errorsOf(base({ receiver_name: "  " }))).toHaveProperty("receiver_name")
  })

  it("FAILED exige motivo y no exige receptor", () => {
    expect(errorsOf(base({ result: "FAILED", receiver_name: "" }))).toEqual({
      failure_reason: "Elegí el motivo.",
    })
    expect(
      errorsOf(base({ result: "FAILED", receiver_name: "", failure_reason: "ABSENT" }))
    ).toEqual({})
  })

  it("PARTIAL exige receptor, motivo y una suma entre 0 y el pendiente", () => {
    const partial = base({ result: "PARTIAL", failure_reason: "REFUSED" })
    expect(errorsOf(partial)).toHaveProperty("items")
    const some = base({
      result: "PARTIAL",
      failure_reason: "REFUSED",
      items: [
        { shipment_item_id: "si-1", pending: "10.000", quantity: "4" },
        { shipment_item_id: "si-2", pending: "5.000", quantity: "" },
      ],
    })
    expect(errorsOf(some)).toEqual({})
    const all = base({
      result: "PARTIAL",
      failure_reason: "REFUSED",
      items: [
        { shipment_item_id: "si-1", pending: "10.000", quantity: "10" },
        { shipment_item_id: "si-2", pending: "5.000", quantity: "5" },
      ],
    })
    expect(errorsOf(all).items).toMatch(/Entregado/)
    expect(errorsOf({ ...some, failure_reason: "" })).toHaveProperty("failure_reason")
  })

  it("rechaza cantidades mayores al pendiente o mal escritas", () => {
    const over = base({
      result: "PARTIAL",
      failure_reason: "OTHER",
      items: [
        { shipment_item_id: "si-1", pending: "10.000", quantity: "11" },
        { shipment_item_id: "si-2", pending: "5.000", quantity: "abc" },
      ],
    })
    const errors = errorsOf(over)
    expect(errors["items.0.quantity"]).toMatch(/superar lo pendiente/)
    expect(errors["items.1.quantity"]).toMatch(/número/)
  })

  it("las coordenadas son opcionales, van de a pares y respetan el rango", () => {
    expect(errorsOf(base({ latitude: "-32.95", longitude: "-60.64" }))).toEqual({})
    expect(errorsOf(base({ latitude: "-32.95" }))).toHaveProperty("longitude")
    expect(errorsOf(base({ latitude: "95", longitude: "10" }))).toHaveProperty("latitude")
    expect(errorsOf(base({ latitude: "10", longitude: "181" }))).toHaveProperty("longitude")
  })
})

describe("buildAttemptData", () => {
  const parse = (input: AttemptInput) => attemptSchema.parse(input)

  it("DELIVERED: receptor y sin ítems (el backend asume todo lo pendiente)", () => {
    const data = buildAttemptData(
      parse(base({ receiver_document: "30111222", location_text: "Puerta principal" }))
    )
    expect(data).toEqual({
      result: "DELIVERED",
      receiver_name: "María Gómez",
      receiver_document: "30111222",
      receiver_relationship: null,
      declared_location_text: "Puerta principal",
    })
    expect(data.items).toBeUndefined()
  })

  it("PARTIAL: solo ítems con cantidad > 0 y coordenadas numéricas", () => {
    const data = buildAttemptData(
      parse(
        base({
          result: "PARTIAL",
          failure_reason: "REFUSED",
          latitude: "-32,95",
          longitude: "-60.64",
          items: [
            { shipment_item_id: "si-1", pending: "10.000", quantity: "4,5" },
            { shipment_item_id: "si-2", pending: "5.000", quantity: "" },
          ],
        })
      )
    )
    expect(data.items).toEqual([{ shipment_item_id: "si-1", delivered_quantity: "4.5" }])
    expect(data.failure_reason).toBe("REFUSED")
    expect(data.declared_latitude).toBe(-32.95)
    expect(data.declared_longitude).toBe(-60.64)
  })

  it("FAILED: sin receptor ni ítems", () => {
    const data = buildAttemptData(
      parse(base({ result: "FAILED", receiver_name: "", failure_reason: "CLOSED" }))
    )
    expect(data).toEqual({ result: "FAILED", failure_reason: "CLOSED" })
  })
})

describe("evidencias", () => {
  const signature = { meta: { evidence_type: "SIGNATURE" as const } }
  const document = { meta: { evidence_type: "DOCUMENT" as const } }

  it("DELIVERED y PARTIAL exigen foto o firma; FAILED no", () => {
    expect(evidenceRequirementError("DELIVERED", [])).toMatch(/foto o la firma/)
    expect(evidenceRequirementError("PARTIAL", [document])).toMatch(/foto o la firma/)
    expect(evidenceRequirementError("DELIVERED", [signature])).toBeNull()
    expect(evidenceRequirementError("FAILED", [])).toBeNull()
  })

  it("valida tipo y tamaño de los archivos", () => {
    expect(evidenceFilesError([{ name: "a.png", type: "image/png", size: 10 }])).toBeNull()
    expect(evidenceFilesError([{ name: "a.gif", type: "image/gif", size: 10 }])).toMatch(
      /a\.gif: Tipo de archivo no admitido/
    )
  })
})

describe("reprogramación y reglas", () => {
  it("la fecha es obligatoria y no puede ser anterior a hoy", () => {
    expect(rescheduleSchema.safeParse({ scheduled_for: "", reason: "" }).success).toBe(false)
    expect(rescheduleSchema.safeParse({ scheduled_for: "2000-01-01", reason: "" }).success).toBe(
      false
    )
    expect(rescheduleSchema.safeParse({ scheduled_for: todayIso(), reason: "" }).success).toBe(true)
  })

  it("totales y acciones: un cliente nunca registra", () => {
    const items = [
      makeDeliveryItem({ pending_quantity: "2.500", delivered_quantity: "1.000" }),
      makeDeliveryItem({ id: "si-2", pending_quantity: "0.500", delivered_quantity: "0.000" }),
    ]
    expect(totalPending(items)).toBe(3)
    expect(totalDelivered(items)).toBe(1)
    const delivery = { can_record: true, can_reschedule: true }
    expect(deliveryActions(delivery, { canRecord: true, isCustomerUser: false })).toEqual({
      record: true,
      reschedule: true,
    })
    expect(deliveryActions(delivery, { canRecord: true, isCustomerUser: true })).toEqual({
      record: false,
      reschedule: false,
    })
    expect(deliveryActions(delivery, { canRecord: false, isCustomerUser: false }).record).toBe(
      false
    )
  })
})
