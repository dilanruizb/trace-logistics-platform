import { describe, expect, it } from "vitest"

import { confirmDispatchSchema, dispatchSchema, toIso } from "@/features/dispatches/dispatch-schema"
import {
  toTrackingEventBody,
  trackingEventSchema,
} from "@/features/shipments/tracking-event-schema"
import { DISPATCH_STATUS_LABELS, SHIPMENT_STATUS_LABELS, formatWeight } from "@/lib/shipment-labels"

function issues(schema: { safeParse: (v: never) => unknown }, value: unknown) {
  const result = schema.safeParse(value as never) as {
    success: boolean
    error?: { issues: { path: PropertyKey[]; message: string }[] }
  }
  return result.success ? [] : result.error!.issues.map((i) => `${i.path.join(".")}: ${i.message}`)
}

const future = new Date(Date.now() + 86_400_000).toISOString().slice(0, 16)
const past = new Date(Date.now() - 86_400_000).toISOString().slice(0, 16)

describe("dispatchSchema", () => {
  const base = {
    warehouse_id: "w1",
    carrier_id: "c1",
    scheduled_at: "",
    vehicle_plate: "",
    driver_name: "",
    notes: "",
  }

  it("exige depósito y transportista", () => {
    expect(issues(dispatchSchema, { ...base, warehouse_id: "" })[0]).toMatch(/^warehouse_id/)
    expect(issues(dispatchSchema, { ...base, carrier_id: "" })[0]).toMatch(/^carrier_id/)
    expect(dispatchSchema.parse(base)).toMatchObject({ vehicle_plate: null, driver_name: null })
  })

  it("permite programar a futuro pero no una fecha inválida", () => {
    expect(issues(dispatchSchema, { ...base, scheduled_at: future })).toEqual([])
    expect(issues(dispatchSchema, { ...base, scheduled_at: "mañana" })[0]).toMatch(/^scheduled_at/)
  })
})

describe("confirmDispatchSchema", () => {
  it("la fecha de despacho no puede ser futura", () => {
    expect(issues(confirmDispatchSchema, { dispatched_at: "", notes: "" })).toEqual([])
    expect(issues(confirmDispatchSchema, { dispatched_at: past, notes: "" })).toEqual([])
    expect(issues(confirmDispatchSchema, { dispatched_at: future, notes: "" })[0]).toMatch(
      /^dispatched_at.*futura/
    )
  })

  it("toIso devuelve null para vacío y ISO UTC para una fecha", () => {
    expect(toIso("")).toBeNull()
    expect(toIso("2026-12-16T10:00")).toMatch(/^2026-12-16T\d{2}:00:00\.000Z$/)
  })
})

describe("trackingEventSchema", () => {
  const base = { status: "IN_TRANSIT", occurred_at: "", location_text: "", notes: "" }

  it("una nota sin estado necesita texto", () => {
    expect(issues(trackingEventSchema, { ...base, status: "" })[0]).toMatch(/^notes/)
    expect(issues(trackingEventSchema, { ...base, status: "", notes: "Llamó" })).toEqual([])
  })

  it("solo admite IN_TRANSIT, OUT_FOR_DELIVERY o nota", () => {
    expect(issues(trackingEventSchema, { ...base, status: "DELIVERED" }).length).toBeGreaterThan(0)
    expect(issues(trackingEventSchema, { ...base, status: "OUT_FOR_DELIVERY" })).toEqual([])
  })

  it("el evento no puede ser futuro y arma el cuerpo del contrato", () => {
    expect(issues(trackingEventSchema, { ...base, occurred_at: future })[0]).toMatch(
      /^occurred_at.*futuro/
    )
    expect(issues(trackingEventSchema, { ...base, occurred_at: "ayer" })[0]).toMatch(/^occurred_at/)
    const noteBody = toTrackingEventBody(
      trackingEventSchema.parse({ ...base, status: "", notes: "Llamó" })
    )
    expect(noteBody).toEqual({
      status: null,
      occurred_at: null,
      location_text: null,
      notes: "Llamó",
    })
    const body = toTrackingEventBody(trackingEventSchema.parse({ ...base, occurred_at: past }))
    expect(body.status).toBe("IN_TRANSIT")
    expect(body.occurred_at).toMatch(/Z$/)
  })
})

describe("etiquetas de envíos", () => {
  it("cubre los 9 estados de envío y los 3 de despacho", () => {
    expect(Object.keys(SHIPMENT_STATUS_LABELS).sort()).toEqual(
      [
        "CANCELLED",
        "DELIVERED",
        "DISPATCHED",
        "FAILED_DELIVERY",
        "IN_TRANSIT",
        "OUT_FOR_DELIVERY",
        "PENDING",
        "READY",
        "RETURNED",
      ].sort()
    )
    expect(Object.keys(DISPATCH_STATUS_LABELS).sort()).toEqual(["CANCELLED", "CONFIRMED", "OPEN"])
  })

  it("formatea el peso con formato local", () => {
    expect(formatWeight("12.500")).toBe("12,5 kg")
    expect(formatWeight(null)).toBe("—")
    expect(formatWeight("")).toBe("—")
  })
})
