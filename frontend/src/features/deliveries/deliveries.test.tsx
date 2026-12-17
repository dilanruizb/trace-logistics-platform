import { fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { SignaturePad } from "@/features/deliveries/signature-pad"
import { knownApiErrorMessage } from "@/lib/api-errors"
import { buildAttemptForm } from "@/services/deliveries"
import { ApiError } from "@/services/api-client"
import {
  makeAttempt,
  makeDelivery,
  makeDeliveryEvidence,
  makeDeliveryItem,
} from "@/test/delivery-fixtures"
import { apiError, mockApi, page } from "@/test/fetch-mock"
import { authResponse, jsonResponse, renderRoute } from "@/test/render"
import { makeShipment } from "@/test/shipment-fixtures"

const CARRIER_BASE = {
  user_type: "external" as const,
  customer: null,
  roles: [{ id: 9, name: "CARRIER", customer_id: null }],
  permissions: ["deliveries.read", "deliveries.record", "shipments.read", "shipments.track"],
}
const CUSTOMER_BASE = {
  user_type: "external" as const,
  customer: { id: "c-1", business_name: "Distribuidora Norte S.A." },
  permissions: ["deliveries.read", "shipments.read"],
}

function deliveryApi(
  delivery = makeDelivery(),
  extra: Parameters<typeof mockApi>[0] = {},
  shipmentStatus = delivery.shipment.status
) {
  return mockApi({
    [`GET /shipments/${delivery.shipment.id}/delivery`]: delivery,
    [`GET /shipments/${delivery.shipment.id}`]: makeShipment({ status: shipmentStatus }),
    ...extra,
  })
}

const FAKE_CONTEXT = {
  lineWidth: 1,
  lineCap: "",
  lineJoin: "",
  strokeStyle: "",
  beginPath: vi.fn(),
  moveTo: vi.fn(),
  lineTo: vi.fn(),
  stroke: vi.fn(),
  clearRect: vi.fn(),
}

beforeEach(() => {
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(
    FAKE_CONTEXT as unknown as CanvasRenderingContext2D
  )
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe("Errores de la Etapa 7", () => {
  it.each([
    "shipment_not_deliverable",
    "delivery_exceeds_pending",
    "evidence_required",
    "max_delivery_attempts_reached",
    "evidence_already_voided",
    "nothing_pending",
    "nothing_to_return",
    "idempotency_conflict",
  ])("%s tiene un mensaje propio en español", (code) => {
    const message = knownApiErrorMessage(new ApiError(409, code, "texto del backend"))
    expect(message).toBeTruthy()
    expect(message).not.toBe("texto del backend")
  })
})

describe("Multipart de entregas", () => {
  it("arma `data` JSON y `file0..` en el orden de las evidencias", async () => {
    const sig = new File(["png"], "firma.png", { type: "image/png" })
    const photo = new File(["jpg"], "foto.jpg", { type: "image/jpeg" })
    const form = buildAttemptForm({ result: "DELIVERED", receiver_name: "María" }, [
      { file: sig, meta: { evidence_type: "SIGNATURE" } },
      { file: photo, meta: { evidence_type: "PHOTO", description: "Puerta" } },
    ])
    const data = JSON.parse(form.get("data") as string)
    expect(data.result).toBe("DELIVERED")
    expect(data.evidences).toEqual([
      { field: "file0", evidence_type: "SIGNATURE" },
      { field: "file1", evidence_type: "PHOTO", description: "Puerta" },
    ])
    expect((form.get("file0") as File).name).toBe("firma.png")
    expect((form.get("file1") as File).name).toBe("foto.jpg")
  })
})

describe("SignaturePad", () => {
  it("dibuja, exporta a PNG y permite borrar", async () => {
    const toBlob = vi
      .spyOn(HTMLCanvasElement.prototype, "toBlob")
      .mockImplementation((callback) => callback(new Blob(["x"], { type: "image/png" })))
    const onChange = vi.fn()
    render(<SignaturePad onChange={onChange} />)
    const canvas = screen.getByRole("img", { name: /Área de firma/ })
    expect(screen.getByRole("button", { name: "Usar firma" })).toBeDisabled()
    fireEvent.pointerDown(canvas, { clientX: 5, clientY: 5, pointerId: 1 })
    fireEvent.pointerMove(canvas, { clientX: 40, clientY: 20, pointerId: 1 })
    fireEvent.pointerUp(canvas, { pointerId: 1 })
    expect(FAKE_CONTEXT.stroke).toHaveBeenCalled()

    await userEvent.click(screen.getByRole("button", { name: "Usar firma" }))
    await waitFor(() => expect(onChange).toHaveBeenCalledTimes(1))
    const file = onChange.mock.calls[0][0] as File
    expect(file.name).toBe("firma.png")
    expect(file.type).toBe("image/png")
    expect(toBlob).toHaveBeenCalled()
    expect(await screen.findByText("Firma adjuntada.")).toBeInTheDocument()

    await userEvent.click(screen.getByRole("button", { name: "Borrar firma" }))
    expect(onChange).toHaveBeenLastCalledWith(null)
  })
})

describe("Cola de entregas", () => {
  it("lista los envíos pendientes con tarjetas y filtra con delivery_state=pending", async () => {
    const api = mockApi({
      "GET /shipments": () =>
        jsonResponse(
          page([
            makeShipment({
              id: "sh-1",
              status: "OUT_FOR_DELIVERY",
              pending_quantity: "10.000",
              delivered_quantity: "0.000",
              delivery_attempts_count: 0,
            }),
            makeShipment({
              id: "sh-2",
              number: "ENV-000002",
              status: "FAILED_DELIVERY",
              pending_quantity: "4.000",
              delivered_quantity: "6.000",
              delivery_attempts_count: 1,
              scheduled_for: "2026-12-20",
            }),
          ])
        ),
    })
    renderRoute("/entregas")
    const list = within(await screen.findByRole("list", { name: "Envíos para entregar" }))
    expect(list.getAllByRole("listitem")).toHaveLength(2)
    const second = within(list.getByRole("listitem", { name: "Envío ENV-000002" }))
    expect(second.getByText("Entrega parcial")).toBeInTheDocument()
    expect(second.getByText(/Pendiente: 4/)).toBeInTheDocument()
    expect(second.getByRole("link", { name: "Registrar entrega" })).toHaveAttribute(
      "href",
      "/entregas/sh-2"
    )
    expect(api.calls("GET /shipments")[0].search).toContain("delivery_state=pending")
  })

  it("un cliente solo ve «Ver entrega»", async () => {
    mockApi({
      "GET /shipments": page([makeShipment({ status: "OUT_FOR_DELIVERY" })]),
    })
    renderRoute("/entregas", { session: authResponse(CUSTOMER_BASE) })
    const link = await screen.findByRole("link", { name: "Ver entrega" })
    expect(link).toHaveAttribute("href", "/entregas/sh-1")
    expect(screen.queryByRole("link", { name: "Registrar entrega" })).not.toBeInTheDocument()
  })

  it("muestra el vacío y el error de la API", async () => {
    mockApi({ "GET /shipments": page([]) })
    const { unmount } = renderRoute("/entregas")
    expect(await screen.findByText("No hay envíos para entregar.")).toBeInTheDocument()
    unmount()
    vi.restoreAllMocks()
    mockApi({ "GET /shipments": () => apiError(500, "internal_error", "boom") })
    renderRoute("/entregas")
    expect(await screen.findByText("No se pudieron cargar las entregas.")).toBeInTheDocument()
  })
})

describe("Detalle de entrega", () => {
  it("muestra ítems entregados/pendientes y el historial con evidencias", async () => {
    deliveryApi(
      makeDelivery({
        shipment: {
          id: "sh-1",
          number: "ENV-000001",
          tracking_code: "TRC7K3M9PQ2X",
          status: "FAILED_DELIVERY",
        },
        items: [makeDeliveryItem({ delivered_quantity: "6.000", pending_quantity: "4.000" })],
        attempts_used: 1,
        can_record: false,
        can_reschedule: true,
        attempts: [
          makeAttempt({
            result: "PARTIAL",
            receiver_name: "María Gómez",
            failure_reason: "REFUSED",
            declared_location: {
              latitude: "-32.950000",
              longitude: "-60.640000",
              text: "Puerta",
              source: "DECLARED",
            },
            items: [
              {
                shipment_item_id: "si-1",
                product_sku: "SKU-001",
                product_name: "Agua",
                delivered_quantity: "6.000",
              },
            ],
            evidences: [makeDeliveryEvidence()],
          }),
        ],
      })
    )
    renderRoute("/entregas/sh-1")
    expect(await screen.findByRole("heading", { name: "ENV-000001" })).toBeInTheDocument()
    expect(screen.getAllByText("Entrega parcial").length).toBeGreaterThan(0)
    const items = within(screen.getByRole("table", { name: "Ítems de la entrega" }))
    expect(items.getByText("SKU-001")).toBeInTheDocument()
    const attempt = within(screen.getByRole("listitem", { name: "Intento 1" }))
    expect(attempt.getByText("María Gómez")).toBeInTheDocument()
    expect(attempt.getByText(/Ubicación declarada: Puerta/)).toBeInTheDocument()
    expect(attempt.getByText(/sin verificar/)).toBeInTheDocument()
    expect(attempt.queryByText(/verificada/i)).not.toBeInTheDocument()
    expect(attempt.getByRole("button", { name: "Descargar entrega.jpg" })).toBeInTheDocument()
    // can_record = false: sin formulario; sí se puede reprogramar y devolver.
    expect(
      screen.queryByRole("form", { name: "Registrar resultado de entrega" })
    ).not.toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Reprogramar" })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Devolver lo pendiente" })).toBeInTheDocument()
  })

  it("descarga la evidencia con fetch autenticado", async () => {
    const api = deliveryApi(
      makeDelivery({ attempts: [makeAttempt({ evidences: [makeDeliveryEvidence()] })] }),
      {
        "GET /delivery-attempts/at-1/evidences/ev-1/download": () =>
          new Response("jpg", {
            status: 200,
            headers: {
              "Content-Type": "image/jpeg",
              "Content-Disposition": 'attachment; filename="entrega.jpg"',
            },
          }),
      }
    )
    Object.assign(URL, { createObjectURL: vi.fn(() => "blob:x"), revokeObjectURL: vi.fn() })
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {})
    renderRoute("/entregas/sh-1")
    await userEvent.click(await screen.findByRole("button", { name: "Descargar entrega.jpg" }))
    await waitFor(() => expect(click).toHaveBeenCalled())
    const call = api.calls("GET /delivery-attempts/at-1/evidences/ev-1/download")[0]
    expect(call.headers.get("Authorization")).toBe("Bearer test-access-token")
  })

  it("anula una evidencia con motivo (interno con deliveries.manage)", async () => {
    const user = userEvent.setup()
    const api = deliveryApi(
      makeDelivery({ attempts: [makeAttempt({ evidences: [makeDeliveryEvidence()] })] }),
      {
        "POST /delivery-attempts/at-1/evidences/ev-1/void": () =>
          jsonResponse(makeDeliveryEvidence({ voided: true })),
      }
    )
    renderRoute("/entregas/sh-1")
    await user.click(await screen.findByRole("button", { name: "Anular entrega.jpg" }))
    const form = within(await screen.findByRole("form", { name: /Anular la evidencia/ }))
    await user.click(form.getByRole("button", { name: "Anular evidencia" }))
    expect(await form.findByText("Ingresá el motivo.")).toBeInTheDocument()
    await user.type(form.getByLabelText("Motivo"), "Foto de otra entrega")
    await user.click(form.getByRole("button", { name: "Anular evidencia" }))
    await waitFor(() =>
      expect(api.calls("POST /delivery-attempts/at-1/evidences/ev-1/void")).toHaveLength(1)
    )
    expect(api.calls("POST /delivery-attempts/at-1/evidences/ev-1/void")[0].body).toEqual({
      reason: "Foto de otra entrega",
    })
  })

  it("no ofrece anular a quien no tiene deliveries.manage ni muestra evidencias anuladas como vigentes", async () => {
    deliveryApi(
      makeDelivery({
        attempts: [
          makeAttempt({
            evidences: [
              makeDeliveryEvidence({
                voided: true,
                voided_at: "2026-12-13T10:00:00Z",
                void_reason: "Error de carga",
              }),
            ],
          }),
        ],
      })
    )
    renderRoute("/entregas/sh-1", {
      session: authResponse({
        permissions: ["deliveries.read", "deliveries.record", "shipments.read"],
      }),
    })
    expect(await screen.findByText("Anulada")).toBeInTheDocument()
    expect(screen.getByText(/Error de carga/)).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /Anular/ })).not.toBeInTheDocument()
  })

  it("cliente: solo lectura, sin formulario ni acciones", async () => {
    deliveryApi(
      makeDelivery({
        can_record: true,
        can_reschedule: true,
        attempts: [makeAttempt({ result: "DELIVERED", receiver_name: "María Gómez" })],
      })
    )
    renderRoute("/entregas/sh-1", { session: authResponse(CUSTOMER_BASE) })
    expect(await screen.findByText("María Gómez")).toBeInTheDocument()
    expect(
      screen.queryByRole("form", { name: "Registrar resultado de entrega" })
    ).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Reprogramar" })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /Devolver/ })).not.toBeInTheDocument()
  })

  it("registra una entrega completa: multipart con Idempotency-Key, archivo y datos", async () => {
    const user = userEvent.setup({ applyAccept: false })
    const api = deliveryApi(makeDelivery(), {
      "POST /shipments/sh-1/delivery-attempts": () =>
        jsonResponse(makeAttempt({ result: "DELIVERED", receiver_name: "María Gómez" }), 201),
    })
    renderRoute("/entregas/sh-1")
    const form = within(await screen.findByRole("form", { name: "Registrar resultado de entrega" }))

    // Sin evidencia: error local, sin llamar a la API.
    await user.type(form.getByLabelText("Nombre del receptor"), "María Gómez")
    await user.click(form.getByRole("button", { name: "Registrar resultado" }))
    expect(
      await form.findByText("Adjuntá al menos una foto o la firma del receptor.")
    ).toBeInTheDocument()
    expect(api.calls("POST /shipments/sh-1/delivery-attempts")).toHaveLength(0)

    const photo = new File(["jpg"], "puerta.jpg", { type: "image/jpeg" })
    await user.upload(form.getByLabelText("Tomar o elegir una foto"), photo)
    expect(form.getByText("puerta.jpg")).toBeInTheDocument()
    await user.click(form.getByRole("button", { name: "Registrar resultado" }))

    await waitFor(() => expect(api.calls("POST /shipments/sh-1/delivery-attempts")).toHaveLength(1))
    const request = api.calls("POST /shipments/sh-1/delivery-attempts")[0]
    expect(request.headers.get("Idempotency-Key")).toMatch(/^[A-Za-z0-9_-]{8,64}$/)
    // El navegador define el Content-Type multipart con su boundary.
    expect(request.headers.get("Content-Type")).toBeNull()
    const data = JSON.parse(request.form!.get("data") as string)
    expect(data).toMatchObject({
      result: "DELIVERED",
      receiver_name: "María Gómez",
      evidences: [{ field: "file0", evidence_type: "PHOTO" }],
    })
    expect((request.form!.get("file0") as File).name).toBe("puerta.jpg")
    expect(await screen.findByText("Resultado registrado")).toBeInTheDocument()
  })

  it("entrega parcial: pide cantidades por ítem y las envía", async () => {
    const user = userEvent.setup({ applyAccept: false })
    const api = deliveryApi(makeDelivery(), {
      "POST /shipments/sh-1/delivery-attempts": () => jsonResponse(makeAttempt(), 201),
    })
    renderRoute("/entregas/sh-1")
    const form = within(await screen.findByRole("form", { name: "Registrar resultado de entrega" }))
    await user.selectOptions(form.getByLabelText("Resultado"), "PARTIAL")
    await user.type(form.getByLabelText("Nombre del receptor"), "María Gómez")
    await user.selectOptions(form.getByLabelText("Motivo de lo no entregado"), "REFUSED")
    await user.upload(
      form.getByLabelText("Tomar o elegir una foto"),
      new File(["jpg"], "p.jpg", { type: "image/jpeg" })
    )
    // Entregar todo lo pendiente no es una entrega parcial.
    await user.type(form.getByLabelText(/Entregado de SKU-001/), "10")
    await user.click(form.getByRole("button", { name: "Registrar resultado" }))
    expect(await form.findByText(/el resultado es «Entregado»/)).toBeInTheDocument()
    expect(api.calls("POST /shipments/sh-1/delivery-attempts")).toHaveLength(0)

    const quantity = form.getByLabelText(/Entregado de SKU-001/)
    await user.clear(quantity)
    await user.type(quantity, "4")
    await user.click(form.getByRole("button", { name: "Registrar resultado" }))
    await waitFor(() => expect(api.calls("POST /shipments/sh-1/delivery-attempts")).toHaveLength(1))
    const data = JSON.parse(
      api.calls("POST /shipments/sh-1/delivery-attempts")[0].form!.get("data") as string
    )
    expect(data.items).toEqual([{ shipment_item_id: "si-1", delivered_quantity: "4" }])
    expect(data.failure_reason).toBe("REFUSED")
  })

  it("muestra el error del backend y reusa la Idempotency-Key al reintentar lo mismo", async () => {
    const user = userEvent.setup({ applyAccept: false })
    let calls = 0
    const api = deliveryApi(makeDelivery(), {
      "POST /shipments/sh-1/delivery-attempts": () => {
        calls += 1
        return calls === 1
          ? apiError(500, "internal_error", "boom")
          : apiError(409, "delivery_exceeds_pending", "x", { pending: "3.000" })
      },
    })
    renderRoute("/entregas/sh-1")
    const form = within(await screen.findByRole("form", { name: "Registrar resultado de entrega" }))
    await user.selectOptions(form.getByLabelText("Resultado"), "FAILED")
    await user.selectOptions(form.getByLabelText("Motivo"), "ABSENT")
    await user.click(form.getByRole("button", { name: "Registrar resultado" }))
    await waitFor(() => expect(calls).toBe(1))
    await user.click(form.getByRole("button", { name: "Registrar resultado" }))
    expect(await screen.findByText(/supera lo que todavía está pendiente/)).toBeInTheDocument()
    const [first, second] = api.calls("POST /shipments/sh-1/delivery-attempts")
    expect(second.headers.get("Idempotency-Key")).toBe(first.headers.get("Idempotency-Key"))
  })

  it("la ubicación del dispositivo se rotula como declarada", async () => {
    const user = userEvent.setup()
    vi.stubGlobal("navigator", {
      ...navigator,
      geolocation: {
        getCurrentPosition: (ok: PositionCallback) =>
          ok({ coords: { latitude: -32.95, longitude: -60.64 } } as GeolocationPosition),
      },
    })
    deliveryApi()
    renderRoute("/entregas/sh-1")
    const form = within(await screen.findByRole("form", { name: "Registrar resultado de entrega" }))
    expect(form.getByText(/la guarda como «declarada» y no la verifica/)).toBeInTheDocument()
    await user.click(form.getByRole("button", { name: "Usar mi ubicación" }))
    await waitFor(() => expect(form.getByLabelText("Latitud declarada")).toHaveValue("-32.950000"))
    expect(form.getByLabelText("Longitud declarada")).toHaveValue("-60.640000")
    expect(screen.queryByText(/verificada/i)).not.toBeInTheDocument()
  })

  it("reprograma una entrega fallida con fecha y motivo", async () => {
    const user = userEvent.setup()
    const api = deliveryApi(
      makeDelivery({
        shipment: {
          id: "sh-1",
          number: "ENV-000001",
          tracking_code: "TRC7K3M9PQ2X",
          status: "FAILED_DELIVERY",
        },
        can_record: false,
        can_reschedule: true,
        attempts_used: 1,
      }),
      { "POST /shipments/sh-1/reschedule": () => jsonResponse(makeDelivery()) }
    )
    renderRoute("/entregas/sh-1")
    await user.click(await screen.findByRole("button", { name: "Reprogramar" }))
    const form = within(await screen.findByRole("form", { name: "Reprogramar entrega" }))
    await user.click(form.getByRole("button", { name: "Reprogramar" }))
    expect(await form.findByText("Elegí la fecha de la nueva entrega.")).toBeInTheDocument()
    fireEvent.change(form.getByLabelText(/Nueva fecha de entrega/), {
      target: { value: "2099-01-15" },
    })
    await user.type(form.getByLabelText("Motivo"), "Volver el sábado")
    await user.click(form.getByRole("button", { name: "Reprogramar" }))
    await waitFor(() => expect(api.calls("POST /shipments/sh-1/reschedule")).toHaveLength(1))
    expect(api.calls("POST /shipments/sh-1/reschedule")[0].body).toEqual({
      scheduled_for: "2099-01-15",
      reason: "Volver el sábado",
    })
  })

  it("usuario transportista: puede registrar pero no devolver ni anular", async () => {
    deliveryApi(makeDelivery({ attempts: [makeAttempt({ evidences: [makeDeliveryEvidence()] })] }))
    renderRoute("/entregas/sh-1", { session: authResponse(CARRIER_BASE) })
    expect(
      await screen.findByRole("form", { name: "Registrar resultado de entrega" })
    ).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /Devolver/ })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /Anular/ })).not.toBeInTheDocument()
  })

  it("error de carga: mensaje y reintento", async () => {
    mockApi({ "GET /shipments/sh-1/delivery": () => apiError(404, "not_found", "no existe") })
    renderRoute("/entregas/sh-1")
    expect(await screen.findByText("No se pudo cargar la entrega.")).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Reintentar" })).toBeInTheDocument()
  })
})

describe("Envío y seguimiento muestran intentos y evidencias", () => {
  it("detalle del envío: sección Entregas para un envío con intentos", async () => {
    mockApi({
      "GET /shipments/sh-1": makeShipment({ status: "FAILED_DELIVERY" }),
      "GET /shipments/sh-1/tracking": { items: [] },
      "GET /shipments/sh-1/delivery": makeDelivery({
        attempts: [makeAttempt({ evidences: [makeDeliveryEvidence()] })],
      }),
    })
    renderRoute("/envios/sh-1")
    expect(await screen.findByRole("list", { name: "Intentos de entrega" })).toBeInTheDocument()
    expect(await screen.findByRole("listitem", { name: "Intento 1" })).toBeInTheDocument()
  })

  it("seguimiento: un envío despachado no consulta entregas", async () => {
    const api = mockApi({
      "GET /shipments/by-tracking/TRC7K3M9PQ2X": makeShipment({ status: "DISPATCHED" }),
      "GET /shipments/sh-1/tracking": { items: [] },
    })
    renderRoute("/seguimiento/TRC7K3M9PQ2X")
    await screen.findByText("Todavía no hay eventos de seguimiento.")
    expect(api.calls("GET /shipments/sh-1/delivery")).toHaveLength(0)
  })

  it("seguimiento: un envío entregado muestra el historial", async () => {
    mockApi({
      "GET /shipments/by-tracking/TRC7K3M9PQ2X": makeShipment({ status: "DELIVERED" }),
      "GET /shipments/sh-1/tracking": { items: [] },
      "GET /shipments/sh-1/delivery": makeDelivery({
        attempts: [makeAttempt({ result: "DELIVERED", receiver_name: "María Gómez" })],
      }),
    })
    renderRoute("/seguimiento/TRC7K3M9PQ2X")
    expect(await screen.findByText("María Gómez")).toBeInTheDocument()
    expect(screen.queryByRole("link", { name: /Ir a registrar/ })).not.toBeInTheDocument()
  })
})
