import { describe, expect, it } from "vitest"

import { describeCoverage } from "@/features/carriers/coverage-format"
import {
  CARRIER_CODE_PATTERN,
  carrierSchema,
  contactSchema,
  coverageRowSchema,
  serviceSchema,
  type CarrierFormInput,
} from "@/features/carriers/carrier-schema"
import type { Carrier } from "@/types/shipments"

function carrier(overrides: Partial<CarrierFormInput> = {}): CarrierFormInput {
  return {
    code: "oca-1",
    name: "OCA S.A.",
    trade_name: "",
    tax_id: "",
    email: "",
    phone: "",
    address: "",
    city: "",
    province: "",
    country_code: "ar",
    website: "",
    notes: "",
    integration_type: "MANUAL",
    tracking_url_template: "",
    ...overrides,
  }
}

function messages(schema: { safeParse: (v: never) => unknown }, value: unknown) {
  const result = schema.safeParse(value as never) as {
    success: boolean
    error?: { issues: { path: PropertyKey[]; message: string }[] }
  }
  return result.success ? [] : result.error!.issues.map((i) => `${i.path.join(".")}: ${i.message}`)
}

describe("carrierSchema", () => {
  it("normaliza el código y el país a mayúsculas", () => {
    const result = carrierSchema(true).parse(carrier())
    expect(result.code).toBe("OCA-1")
    expect(result.country_code).toBe("AR")
    expect(result.trade_name).toBeNull()
  })

  it("valida el código del contrato solo al crear", () => {
    for (const code of ["", "A", "-OCA", "OCA CORREO", "A".repeat(21)]) {
      expect(
        messages(carrierSchema(true), carrier({ code })).some((m) => m.startsWith("code"))
      ).toBe(true)
    }
    expect(messages(carrierSchema(false), carrier({ code: "" }))).toEqual([])
    expect(CARRIER_CODE_PATTERN.test("AB")).toBe(true)
    expect(CARRIER_CODE_PATTERN.test("A".repeat(20))).toBe(true)
  })

  it("exige razón social, país ISO y email válido", () => {
    expect(messages(carrierSchema(true), carrier({ name: "  " }))[0]).toMatch(/^name/)
    expect(messages(carrierSchema(true), carrier({ country_code: "ARG" }))[0]).toMatch(
      /^country_code/
    )
    expect(messages(carrierSchema(true), carrier({ email: "no-es-email" }))[0]).toMatch(/^email/)
  })

  it("la plantilla de seguimiento necesita {tracking} y http(s)", () => {
    const schema = carrierSchema(true)
    expect(
      messages(schema, carrier({ tracking_url_template: "https://x.test/sin-marcador" }))[0]
    ).toMatch(/^tracking_url_template.*\{tracking\}/)
    expect(
      messages(schema, carrier({ tracking_url_template: "ftp://x.test/{tracking}" }))[0]
    ).toMatch(/^tracking_url_template.*http/)
    expect(
      messages(schema, carrier({ tracking_url_template: "https://x.test/t?c={tracking}" }))
    ).toEqual([])
  })
})

describe("serviceSchema", () => {
  const base = {
    code: "std",
    name: "Estándar",
    service_type: "STANDARD",
    max_weight_kg: "",
    max_packages: "",
  }

  it("acepta peso con coma y deja vacíos los límites opcionales como null", () => {
    expect(serviceSchema(true).parse(base)).toMatchObject({
      code: "STD",
      max_weight_kg: null,
      max_packages: null,
    })
    expect(
      serviceSchema(true).parse({ ...base, max_weight_kg: "25,5", max_packages: "3" })
    ).toMatchObject({ max_weight_kg: "25.5", max_packages: 3 })
  })

  it("rechaza pesos y cantidades no positivas o con demasiados decimales", () => {
    for (const max_weight_kg of ["0", "-1", "abc", "1.2345"]) {
      expect(messages(serviceSchema(true), { ...base, max_weight_kg })[0]).toMatch(/^max_weight_kg/)
    }
    for (const max_packages of ["0", "-2", "1.5", "tres"]) {
      expect(messages(serviceSchema(true), { ...base, max_packages })[0]).toMatch(/^max_packages/)
    }
  })

  it("el código se valida solo al crear", () => {
    expect(messages(serviceSchema(true), { ...base, code: "x" })[0]).toMatch(/^code/)
    expect(messages(serviceSchema(false), { ...base, code: "x" })).toEqual([])
  })
})

describe("contactSchema y coverageRowSchema", () => {
  it("el contacto necesita nombre", () => {
    expect(
      messages(contactSchema, { name: " ", role: "", email: "", phone: "", is_primary: false })[0]
    ).toMatch(/^name/)
  })

  const row = {
    country_code: "ar",
    province: "",
    postal_code_from: "",
    postal_code_to: "",
    service_id: "",
  }

  it("una regla sin provincia ni rango cubre todo el país", () => {
    expect(coverageRowSchema.parse(row)).toMatchObject({
      country_code: "AR",
      province: null,
      postal_code_from: null,
      postal_code_to: null,
      service_id: null,
    })
  })

  it("el rango postal es completo y ordenado", () => {
    expect(messages(coverageRowSchema, { ...row, postal_code_from: "1000" })[0]).toMatch(
      /^postal_code_to/
    )
    expect(messages(coverageRowSchema, { ...row, postal_code_to: "1000" })[0]).toMatch(
      /^postal_code_from/
    )
    expect(
      messages(coverageRowSchema, { ...row, postal_code_from: "2000", postal_code_to: "1000" })[0]
    ).toMatch(/^postal_code_to/)
    expect(
      messages(coverageRowSchema, { ...row, postal_code_from: "1000", postal_code_to: "2000" })
    ).toEqual([])
  })
})

describe("describeCoverage", () => {
  const services = [{ id: "s1", name: "Express" }] as Carrier["services"]

  it("resume provincia, rango y servicio", () => {
    expect(
      describeCoverage(
        {
          id: "c1",
          country_code: "AR",
          province: "Córdoba",
          postal_code_from: "5000",
          postal_code_to: "5200",
          service_id: "s1",
        },
        services
      )
    ).toBe("Córdoba (AR) · CP 5000 a 5200 · Express")
    expect(
      describeCoverage(
        {
          id: "c2",
          country_code: "UY",
          province: null,
          postal_code_from: null,
          postal_code_to: null,
          service_id: null,
        },
        services
      )
    ).toBe("Todo UY · Todos los servicios")
  })
})
