import { describe, expect, it } from "vitest"

import {
  assignSchema,
  guessEvidenceType,
  incidentSchema,
  incidentTypeSchema,
  localToIso,
  prioritySchema,
  resolveSchema,
  toIncidentBody,
  type IncidentFormInput,
} from "@/features/incidents/incident-schema"

const NOW = Date.parse("2026-12-17T12:00:00Z")

function base(overrides: Partial<IncidentFormInput> = {}): IncidentFormInput {
  return {
    type_id: "it-1",
    customer_id: "c-1",
    warehouse_id: "",
    title: "  Faltan cajas  ",
    description: "Detalle",
    priority: "",
    occurred_at: "",
    product_id: "",
    lot_id: "",
    serial_id: "",
    quantity: "",
    assignee_id: "",
    ...overrides,
  }
}

const schema = (needsCustomer = true) => incidentSchema(needsCustomer, () => NOW)

describe("incidentSchema", () => {
  it("acepta lo mínimo y recorta el título", () => {
    const result = schema().safeParse(base())
    expect(result.success).toBe(true)
    expect(result.data?.title).toBe("Faltan cajas")
  })

  it("exige tipo, cliente (internos), título y descripción", () => {
    const result = schema().safeParse(
      base({ type_id: "", customer_id: "", title: "", description: "" })
    )
    expect(result.success).toBe(false)
    const fields = result.error?.issues.map((issue) => issue.path[0])
    expect(fields).toEqual(
      expect.arrayContaining(["type_id", "customer_id", "title", "description"])
    )
  })

  it("no exige cliente a los usuarios de cliente", () => {
    expect(schema(false).safeParse(base({ customer_id: "" })).success).toBe(true)
  })

  it("rechaza fechas futuras pero tolera 30 s de reloj", () => {
    const future = new Date(NOW + 60_000).toISOString()
    const near = new Date(NOW + 20_000).toISOString()
    expect(schema().safeParse(base({ occurred_at: future })).success).toBe(false)
    expect(schema().safeParse(base({ occurred_at: near })).success).toBe(true)
  })

  it("la cantidad es positiva, con hasta 3 decimales y requiere producto", () => {
    expect(schema().safeParse(base({ quantity: "0" })).success).toBe(false)
    expect(schema().safeParse(base({ quantity: "1,2345" })).success).toBe(false)
    expect(schema().safeParse(base({ quantity: "2" })).success).toBe(false)
    expect(schema().safeParse(base({ quantity: "2,5", product_id: "p-1" })).success).toBe(true)
  })

  it("lote o serie requieren producto", () => {
    expect(schema().safeParse(base({ lot_id: "l-1" })).success).toBe(false)
    expect(schema().safeParse(base({ serial_id: "s-1" })).success).toBe(false)
    expect(schema().safeParse(base({ lot_id: "l-1", product_id: "p-1" })).success).toBe(true)
  })
})

describe("toIncidentBody", () => {
  it("omite vacíos, normaliza la cantidad y envía la operación relacionada", () => {
    const values = schema().parse(base({ product_id: "p-1", quantity: "2,5", priority: "HIGH" }))
    expect(toIncidentBody(values, { type: "ORDER", id: "o-1" }, false)).toEqual({
      type_id: "it-1",
      customer_id: "c-1",
      title: "Faltan cajas",
      description: "Detalle",
      priority: "HIGH",
      related: { type: "ORDER", id: "o-1" },
      product_id: "p-1",
      quantity: "2.5",
    })
  })

  it("los usuarios de cliente no envían cliente, depósito ni responsable", () => {
    const values = schema(false).parse(
      base({ customer_id: "c-9", warehouse_id: "w-1", assignee_id: "u-1" })
    )
    const body = toIncidentBody(values, null, true)
    expect(body).not.toHaveProperty("customer_id")
    expect(body).not.toHaveProperty("warehouse_id")
    expect(body).not.toHaveProperty("assignee_id")
    expect(body).not.toHaveProperty("related")
  })
})

describe("acciones", () => {
  it("resolver exige causa, acción y resultado", () => {
    const result = resolveSchema.safeParse({
      cause: "",
      corrective_action: "",
      result: "",
      notes: "",
      compensation_type: "",
      compensation_id: "",
    })
    expect(result.success).toBe(false)
  })

  it("el registro compensatorio necesita tipo e identificador juntos", () => {
    const valid = {
      cause: "c",
      corrective_action: "a",
      result: "COMPENSATED",
      notes: "",
      compensation_type: "",
      compensation_id: "",
    }
    expect(resolveSchema.safeParse(valid).success).toBe(true)
    expect(resolveSchema.safeParse({ ...valid, compensation_type: "RECEIPT" }).success).toBe(false)
    expect(resolveSchema.safeParse({ ...valid, compensation_id: "x" }).success).toBe(false)
    expect(
      resolveSchema.safeParse({ ...valid, compensation_type: "RECEIPT", compensation_id: "r-1" })
        .success
    ).toBe(true)
  })

  it("asignar y cambiar prioridad exigen sus campos", () => {
    expect(assignSchema.safeParse({ assignee_id: "", comment: "" }).success).toBe(false)
    expect(prioritySchema.safeParse({ priority: "HIGH", reason: " " }).success).toBe(false)
    expect(prioritySchema.safeParse({ priority: "HIGH", reason: "Urgente" }).success).toBe(true)
  })

  it("el código del tipo se normaliza a mayúsculas y valida el formato", () => {
    const schemaCreate = incidentTypeSchema(true)
    const input = {
      name: "Otro",
      description: "",
      default_priority: "LOW",
      requires_closure_approval: false,
    }
    expect(schemaCreate.safeParse({ ...input, code: "mi_tipo" }).data?.code).toBe("MI_TIPO")
    expect(schemaCreate.safeParse({ ...input, code: "1AB" }).success).toBe(false)
    expect(schemaCreate.safeParse({ ...input, code: "AB" }).success).toBe(false)
  })
})

describe("utilidades", () => {
  it("localToIso devuelve null para vacío o inválido", () => {
    expect(localToIso("")).toBeNull()
    expect(localToIso("no")).toBeNull()
    expect(localToIso("2026-12-10T09:00")).toMatch(/Z$/)
  })

  it("un PDF es documento y el resto foto", () => {
    expect(guessEvidenceType({ type: "application/pdf" })).toBe("DOCUMENT")
    expect(guessEvidenceType({ type: "image/png" })).toBe("PHOTO")
  })
})
