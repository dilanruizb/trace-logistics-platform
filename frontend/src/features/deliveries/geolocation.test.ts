import { afterEach, describe, expect, it, vi } from "vitest"

import { formatCoordinate, requestPosition } from "@/features/deliveries/geolocation"
import { round3, todayIso, toNumber } from "@/features/deliveries/delivery-rules"

function stubGeolocation(geolocation: unknown) {
  vi.stubGlobal("navigator", { ...globalThis.navigator, geolocation })
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe("requestPosition (ubicación declarada)", () => {
  it("devuelve latitud y longitud como texto con 6 decimales", async () => {
    stubGeolocation({
      getCurrentPosition: (ok: (position: unknown) => void) =>
        ok({ coords: { latitude: -34.60371234, longitude: -58.38159999 } }),
    })
    await expect(requestPosition()).resolves.toEqual({
      latitude: "-34.603712",
      longitude: "-58.381600",
    })
  })

  it("avisa que se puede escribir a mano cuando se niega el permiso", async () => {
    stubGeolocation({
      getCurrentPosition: (_ok: unknown, fail: (error: { code: number }) => void) =>
        fail({ code: 1 }),
    })
    await expect(requestPosition()).rejects.toThrow(/permiso/)
  })

  it("avisa de un error genérico de posición", async () => {
    stubGeolocation({
      getCurrentPosition: (_ok: unknown, fail: (error: { code: number }) => void) =>
        fail({ code: 2 }),
    })
    await expect(requestPosition()).rejects.toThrow(/No se pudo obtener la ubicación/)
  })

  it("falla con un mensaje claro si el dispositivo no tiene geolocalización", async () => {
    stubGeolocation(undefined)
    await expect(requestPosition()).rejects.toThrow(/no permite obtener la ubicación/)
  })

  it("nunca llama «verificada» a la ubicación", async () => {
    stubGeolocation({
      getCurrentPosition: (ok: (position: unknown) => void) =>
        ok({ coords: { latitude: 1, longitude: 2 } }),
    })
    const position = await requestPosition()
    expect(Object.keys(position).sort()).toEqual(["latitude", "longitude"])
    expect(formatCoordinate(1)).toBe("1.000000")
  })
})

describe("utilidades de cantidades y fechas", () => {
  it("round3 y toNumber toleran comas, vacíos y valores inválidos", () => {
    expect(round3(0.1 + 0.2)).toBe(0.3)
    expect(toNumber("2,5")).toBe(2.5)
    expect(toNumber("")).toBe(0)
    expect(toNumber(null)).toBe(0)
    expect(toNumber("abc")).toBe(0)
  })

  it("todayIso usa la fecha local con ceros a la izquierda", () => {
    expect(todayIso(new Date(2026, 0, 5, 23, 59))).toBe("2026-01-05")
    expect(todayIso(new Date(2026, 11, 17))).toBe("2026-12-17")
  })
})
