import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { apiError, mockApi, page } from "@/test/fetch-mock"
import { authResponse, jsonResponse, renderRoute } from "@/test/render"
import { makeCarrier, makeDispatch, makeShipment } from "@/test/shipment-fixtures"

const ready = makeShipment({ id: "sh-1", number: "ENV-000001", status: "READY" })

describe("Despachos", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("la lista muestra los despachos con su estado y filtra por transportista", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /dispatches": page([makeDispatch()]),
      "GET /carriers": page([makeCarrier()]),
      "GET /warehouses": page([]),
    })
    renderRoute("/despachos")
    const table = await screen.findByRole("table", { name: "Despachos" })
    expect(await within(table).findByRole("link", { name: "DSP-000001" })).toHaveAttribute(
      "href",
      "/despachos/d-1"
    )
    expect(within(table).getByText("Abierto")).toBeInTheDocument()
    await screen.findByRole("option", { name: "Transportes del Sur S.A." })
    await user.selectOptions(screen.getByLabelText("Filtrar por transportista"), "ca-1")
    await waitFor(() =>
      expect(
        new URLSearchParams(api.calls("GET /dispatches").at(-1)?.search).get("carrier_id")
      ).toBe("ca-1")
    )
  })

  it("el alta solo ofrece envíos preparados del depósito y transportista elegidos", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /dispatches": page([]),
      "GET /warehouses": page([
        {
          id: "w-1",
          code: "DEP1",
          name: "Depósito 1",
          is_active: true,
        },
      ]),
      "GET /carriers": page([makeCarrier()]),
      // El backend filtra por parámetros; el cliente además descarta lo incompatible.
      "GET /shipments": page([
        ready,
        makeShipment({ id: "sh-x", number: "ENV-000009", status: "READY", warehouse_id: "w-2" }),
        makeShipment({
          id: "sh-y",
          number: "ENV-000010",
          status: "READY",
          dispatch_id: "d-5",
          dispatch_number: "DSP-000005",
        }),
      ]),
      "POST /dispatches": () => jsonResponse(makeDispatch(), 201),
      "GET /dispatches/d-1": makeDispatch(),
    })
    renderRoute("/despachos")
    await user.click(await screen.findByRole("button", { name: "Nuevo despacho" }))
    const form = within(await screen.findByRole("form", { name: "Nuevo despacho" }))
    expect(
      form.getByText("Elegí el depósito y el transportista para ver los envíos preparados.")
    ).toBeInTheDocument()
    await screen.findByRole("option", { name: /DEP1/ })
    await screen.findByRole("option", { name: "Transportes del Sur S.A." })
    await user.selectOptions(form.getByLabelText(/Depósito/), "w-1")
    await user.selectOptions(form.getByLabelText(/Transportista/), "ca-1")

    const list = within(await form.findByRole("list", { name: "Envíos preparados" }))
    expect(list.getAllByRole("listitem")).toHaveLength(1)
    expect(list.getByText("ENV-000001")).toBeInTheDocument()
    expect(list.queryByText("ENV-000009")).not.toBeInTheDocument()
    expect(list.queryByText("ENV-000010")).not.toBeInTheDocument()
    const search = new URLSearchParams(api.calls("GET /shipments").at(-1)?.search)
    expect(search.get("status")).toBe("READY")
    expect(search.get("warehouse_id")).toBe("w-1")
    expect(search.get("carrier_id")).toBe("ca-1")

    await user.click(list.getByRole("checkbox"))
    await user.click(form.getByRole("button", { name: "Crear despacho" }))
    await waitFor(() => expect(api.calls("POST /dispatches")).toHaveLength(1))
    expect(api.calls("POST /dispatches")[0].body).toMatchObject({
      warehouse_id: "w-1",
      carrier_id: "ca-1",
      shipment_ids: ["sh-1"],
    })
    expect(await screen.findByRole("heading", { name: "DSP-000001" })).toBeInTheDocument()
  })

  it("el detalle muestra envíos, totales y confirma con fecha y observaciones", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /dispatches/d-1": makeDispatch(),
      "POST /dispatches/d-1/confirm": () => jsonResponse(makeDispatch({ status: "CONFIRMED" })),
    })
    renderRoute("/despachos/d-1")
    expect(await screen.findByRole("heading", { name: "DSP-000001" })).toBeInTheDocument()
    expect(screen.getByRole("table", { name: "Envíos del despacho" })).toBeInTheDocument()
    expect(screen.getByText("Total de paquetes")).toBeInTheDocument()
    expect(screen.getByRole("link", { name: /Manifiesto/ })).toHaveAttribute(
      "href",
      "/despachos/d-1/manifiesto"
    )

    await user.click(screen.getByRole("button", { name: "Confirmar despacho" }))
    const form = within(await screen.findByRole("form", { name: "Confirmar despacho" }))
    // Una fecha futura se rechaza antes de enviar.
    await user.type(form.getByLabelText(/Fecha y hora de salida/), "2999-01-01T10:00")
    await user.click(form.getByRole("button", { name: "Confirmar despacho" }))
    expect(await form.findByText("La fecha de despacho no puede ser futura.")).toBeInTheDocument()
    expect(api.calls("POST /dispatches/d-1/confirm")).toHaveLength(0)

    await user.clear(form.getByLabelText(/Fecha y hora de salida/))
    await user.type(form.getByLabelText("Observaciones"), "Salida 8 h")
    await user.click(form.getByRole("button", { name: "Confirmar despacho" }))
    await waitFor(() => expect(api.calls("POST /dispatches/d-1/confirm")).toHaveLength(1))
    expect(api.calls("POST /dispatches/d-1/confirm")[0].body).toEqual({
      dispatched_at: null,
      notes: "Salida 8 h",
    })
  })

  it("muestra location_outbound_blocked si la confirmación falla por la ubicación", async () => {
    const user = userEvent.setup()
    mockApi({
      "GET /dispatches/d-1": makeDispatch(),
      "POST /dispatches/d-1/confirm": () => apiError(409, "location_outbound_blocked"),
    })
    renderRoute("/despachos/d-1")
    await user.click(await screen.findByRole("button", { name: "Confirmar despacho" }))
    const form = within(await screen.findByRole("form", { name: "Confirmar despacho" }))
    await user.click(form.getByRole("button", { name: "Confirmar despacho" }))
    expect(await form.findByText(/bloqueada para salida/)).toBeInTheDocument()
  })

  it("no se puede confirmar un despacho sin envíos; cancelar pide motivo", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /dispatches/d-1": makeDispatch({ shipments: [], total_packages: 0 }),
      "POST /dispatches/d-1/cancel": () => jsonResponse(makeDispatch({ status: "CANCELLED" })),
    })
    renderRoute("/despachos/d-1")
    expect(await screen.findByRole("button", { name: "Confirmar despacho" })).toBeDisabled()
    await user.click(screen.getByRole("button", { name: "Cancelar despacho" }))
    const form = within(await screen.findByRole("form", { name: /Cancelar DSP-000001/ }))
    await user.type(form.getByLabelText("Motivo"), "Camión no llegó")
    await user.click(form.getByRole("button", { name: "Cancelar despacho" }))
    await waitFor(() => expect(api.calls("POST /dispatches/d-1/cancel")).toHaveLength(1))
    expect(api.calls("POST /dispatches/d-1/cancel")[0].body).toEqual({ reason: "Camión no llegó" })
  })

  it("un despacho confirmado ya no se edita; quitar un envío del abierto pide confirmación", async () => {
    const user = userEvent.setup()
    const confirmed = makeDispatch({ status: "CONFIRMED" })
    const api = mockApi({
      "GET /dispatches/d-1": confirmed,
      "POST /dispatches/d-1/shipments/sh-1/remove": () => jsonResponse(makeDispatch()),
    })
    const first = renderRoute("/despachos/d-1")
    await screen.findByRole("heading", { name: "DSP-000001" })
    for (const name of [
      "Confirmar despacho",
      "Cancelar despacho",
      "Agregar envíos",
      "Quitar ENV-000001",
    ]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument()
    }
    first.unmount()
    vi.restoreAllMocks()

    const open = mockApi({
      "GET /dispatches/d-1": makeDispatch(),
      "POST /dispatches/d-1/shipments/sh-1/remove": () => jsonResponse(makeDispatch()),
    })
    renderRoute("/despachos/d-1")
    await user.click(await screen.findByRole("button", { name: "Quitar ENV-000001" }))
    await user.click(
      within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Quitar envío" })
    )
    await waitFor(() =>
      expect(open.calls("POST /dispatches/d-1/shipments/sh-1/remove")).toHaveLength(1)
    )
    expect(api.calls("POST /dispatches/d-1/shipments/sh-1/remove")).toHaveLength(0)
  })

  it("sube un documento con su tipo y rechaza archivos no admitidos", async () => {
    const user = userEvent.setup({ applyAccept: false })
    const api = mockApi({
      "GET /dispatches/d-1": makeDispatch(),
      "POST /dispatches/d-1/documents": () => jsonResponse({}, 201),
    })
    renderRoute("/despachos/d-1")
    const input = await screen.findByLabelText("Archivo")
    await user.upload(input, new File(["x"], "virus.exe", { type: "application/x-msdownload" }))
    await user.click(screen.getByRole("button", { name: "Subir documento" }))
    expect(await screen.findByText(/Tipo de archivo no admitido/)).toBeInTheDocument()
    expect(api.calls("POST /dispatches/d-1/documents")).toHaveLength(0)

    await user.upload(input, new File(["%PDF"], "remito.pdf", { type: "application/pdf" }))
    await user.selectOptions(screen.getByLabelText("Tipo de documento"), "GUIA")
    await user.click(screen.getByRole("button", { name: "Subir documento" }))
    await waitFor(() => expect(api.calls("POST /dispatches/d-1/documents")).toHaveLength(1))
  })

  it("el manifiesto muestra los envíos, paquetes y destinos con el botón de imprimir", async () => {
    const print = vi.spyOn(window, "print").mockImplementation(() => undefined)
    const user = userEvent.setup()
    mockApi({
      "GET /dispatches/d-1/manifest": {
        dispatch: { number: "DSP-000001", warehouse_code: "DEP1", vehicle_plate: "AB123CD" },
        carrier: { name: "Transportes del Sur S.A.", tax_id: "30-12345678-9" },
        shipments: [
          {
            number: "ENV-000001",
            tracking_code: "TRC7K3M9PQ2X",
            order_number: "PED-000001",
            customer_name: "Distribuidora Norte S.A.",
            destination: { recipient_name: "Kiosco Centro", address: "San Martín 100" },
            packages_count: 1,
            total_weight_kg: "5.500",
            packages: [
              {
                number: "BUL-000001",
                package_type: "BOX",
                weight_kg: "5.500",
                items: [{ product_sku: "SKU-001", product_name: "Agua", quantity: "4.000" }],
              },
            ],
          },
        ],
        total_packages: 1,
        total_weight_kg: "5.500",
      },
    })
    renderRoute("/despachos/d-1/manifiesto")
    const manifest = within(await screen.findByRole("article", { name: "Manifiesto de despacho" }))
    expect(manifest.getByText("ENV-000001")).toBeInTheDocument()
    expect(manifest.getByText(/Kiosco Centro/)).toBeInTheDocument()
    expect(manifest.getByText(/BUL-000001/)).toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "Imprimir" }))
    expect(print).toHaveBeenCalled()
  })

  it("los usuarios sin shipments.manage no ven acciones ni el botón de alta", async () => {
    mockApi({ "GET /dispatches": page([makeDispatch()]), "GET /dispatches/d-1": makeDispatch() })
    const session = authResponse({ permissions: ["shipments.read"] })
    const first = renderRoute("/despachos", { session })
    await screen.findByRole("table", { name: "Despachos" })
    expect(screen.queryByRole("button", { name: "Nuevo despacho" })).not.toBeInTheDocument()
    first.unmount()
    renderRoute("/despachos/d-1", { session })
    await screen.findByRole("heading", { name: "DSP-000001" })
    expect(screen.queryByRole("button", { name: "Confirmar despacho" })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Subir documento" })).not.toBeInTheDocument()
  })
})
