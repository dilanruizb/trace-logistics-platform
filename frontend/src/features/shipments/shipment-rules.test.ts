import { describe, expect, it } from "vitest"

import {
  compatibleShipments,
  isCarrierUser,
  packableByLine,
  safeTrackingUrl,
  shipmentActions,
} from "@/features/shipments/shipment-rules"
import { makeOrderLine } from "@/test/order-fixtures"
import { makePackage, makePackageItem, makeShipment } from "@/test/shipment-fixtures"
import { SHIPMENT_STATUSES } from "@/types/shipments"

const manager = { canManage: true, canTrack: true }

describe("shipmentActions", () => {
  it("pendiente: marcar listo, cancelar y armar paquetes; sin reabrir ni devolver", () => {
    const a = shipmentActions("PENDING", manager)
    expect(a).toMatchObject({
      markReady: true,
      reopen: false,
      cancel: true,
      return: false,
      editPackages: true,
      addEvent: false,
    })
  })

  it("preparado: reabrir y cancelar, no editar paquetes; la referencia externa sí", () => {
    const a = shipmentActions("READY", manager)
    expect(a).toMatchObject({
      markReady: false,
      reopen: true,
      cancel: true,
      editPackages: false,
      editReference: true,
    })
  })

  it("despachado y en curso: devolver y registrar eventos con la transición válida", () => {
    expect(shipmentActions("DISPATCHED", manager)).toMatchObject({
      return: true,
      cancel: false,
      addEvent: true,
      eventStatuses: ["IN_TRANSIT"],
    })
    expect(shipmentActions("IN_TRANSIT", manager).eventStatuses).toEqual(["OUT_FOR_DELIVERY"])
    expect(shipmentActions("OUT_FOR_DELIVERY", manager).eventStatuses).toEqual(["IN_TRANSIT"])
    // Entrega fallida: solo notas y devolución (la reprogramación es de la Etapa 7).
    const failed = shipmentActions("FAILED_DELIVERY", manager)
    expect(failed.return).toBe(true)
    expect(failed.addEvent).toBe(true)
    expect(failed.eventStatuses).toEqual([])
  })

  it("estados finales no admiten acciones", () => {
    for (const status of ["DELIVERED", "RETURNED", "CANCELLED"] as const) {
      const a = shipmentActions(status, manager)
      expect(
        [a.markReady, a.reopen, a.cancel, a.return, a.editPackages, a.addEvent].some(Boolean)
      ).toBe(false)
    }
  })

  it("sin shipments.manage solo puede registrar eventos (transportista) o nada (cliente)", () => {
    for (const status of SHIPMENT_STATUSES) {
      const a = shipmentActions(status, { canManage: false, canTrack: false })
      const { eventStatuses, ...flags } = a
      expect(eventStatuses).toEqual([])
      expect(Object.values(flags).some(Boolean)).toBe(false)
    }
    const carrier = shipmentActions("IN_TRANSIT", { canManage: false, canTrack: true })
    expect(carrier.addEvent).toBe(true)
    expect(carrier.return).toBe(false)
    expect(carrier.cancel).toBe(false)
  })
})

describe("packableByLine", () => {
  const line = makeOrderLine({ id: "ol-1", picked_quantity: "10.000", shipped_quantity: "2.000" })

  it("resta lo enviado, lo empacado en otros envíos abiertos y en este envío", () => {
    const other = makeShipment({
      id: "sh-2",
      status: "READY",
      items_summary: [
        {
          order_line_id: "ol-1",
          product_id: "p-1",
          product_sku: "SKU-001",
          product_name: "x",
          quantity: "3.000",
        },
      ],
    })
    const current = [makePackage({ items: [makePackageItem({ quantity: "1.000" })] })]
    expect(packableByLine([line], [other], current)).toEqual({ "ol-1": 4 })
  })

  it("no descuenta dos veces los envíos ya despachados (están en shipped_quantity)", () => {
    const dispatched = makeShipment({ id: "sh-3", status: "DISPATCHED" })
    expect(packableByLine([line], [dispatched], [])).toEqual({ "ol-1": 8 })
  })

  it("nunca es negativo", () => {
    const current = [makePackage({ items: [makePackageItem({ quantity: "50.000" })] })]
    expect(packableByLine([line], [], current)).toEqual({ "ol-1": 0 })
  })
})

describe("compatibleShipments", () => {
  it("solo preparados, del mismo depósito y transportista, sin despacho", () => {
    const ok = makeShipment({ id: "a", status: "READY" })
    const list = [
      ok,
      makeShipment({ id: "b", status: "PENDING" }),
      makeShipment({ id: "c", status: "READY", warehouse_id: "w-2" }),
      makeShipment({ id: "d", status: "READY", carrier_id: "ca-2" }),
      makeShipment({ id: "e", status: "READY", dispatch_id: "d-9" }),
    ]
    expect(compatibleShipments(list, "w-1", "ca-1")).toEqual([ok])
  })
})

describe("safeTrackingUrl / isCarrierUser", () => {
  it("rechaza esquemas que no sean http(s)", () => {
    expect(safeTrackingUrl("https://x.example/t?c=1")).toBe("https://x.example/t?c=1")
    expect(safeTrackingUrl("javascript:alert(1)")).toBeNull()
    expect(safeTrackingUrl(null)).toBeNull()
  })

  it("reconoce al usuario transportista por el campo carrier o el rol CARRIER", () => {
    expect(
      isCarrierUser({ carrier: null, roles: [{ id: 1, name: "CARRIER", customer_id: null }] })
    ).toBe(true)
    expect(isCarrierUser({ carrier: { id: "ca-1", name: "x" }, roles: [] })).toBe(true)
    expect(isCarrierUser({ roles: [{ id: 2, name: "CUSTOMER_USER", customer_id: "c-1" }] })).toBe(
      false
    )
  })
})
