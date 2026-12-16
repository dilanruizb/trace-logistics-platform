import { fireEvent, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { makeProduct } from "@/test/catalog-fixtures"
import { apiError, mockApi, page } from "@/test/fetch-mock"
import {
  makeLocation,
  makeOrderLine,
  makeReceipt,
  makeReceiptOrder,
  makeWarehouse,
} from "@/test/inventory-fixtures"
import { jsonResponse, renderRoute } from "@/test/render"

const ORDER = makeReceiptOrder({
  lines: [
    makeOrderLine(),
    makeOrderLine({
      id: "ol-2",
      product_id: "p-2",
      product_sku: "SKU-LOT",
      product_name: "Yogur",
      tracking_type: "LOT",
    }),
    makeOrderLine({
      id: "ol-3",
      product_id: "p-3",
      product_sku: "SKU-SER",
      product_name: "Notebook",
      tracking_type: "SERIAL",
      expected_quantity: "2.000",
      pending_quantity: "2.000",
    }),
  ],
})

function receivingApi(overrides: Record<string, unknown> = {}) {
  return mockApi({
    "GET /receipt-orders/ro-1": ORDER,
    "GET /products/p-1": makeProduct(),
    "GET /products/p-2": makeProduct({
      id: "p-2",
      sku: "SKU-LOT",
      name: "Yogur",
      tracking_type: "LOT",
      requires_expiration: true,
    }),
    "GET /products/p-3": makeProduct({
      id: "p-3",
      sku: "SKU-SER",
      name: "Notebook",
      tracking_type: "SERIAL",
    }),
    "GET /products": page([]),
    "GET /warehouses/w-1": makeWarehouse({
      settings: { default_receiving_location_id: "loc-1", notes: null },
    }),
    "GET /locations": page([
      makeLocation(),
      makeLocation({
        id: "loc-2",
        code: "P1",
        full_code: "DEP1/A/P1",
        name: null,
        location_type: "POSITION",
        special_purpose: null,
      }),
    ]),
    "GET /receipts/r-1": makeReceipt(),
    ...overrides,
  })
}

async function openForm() {
  const user = userEvent.setup()
  renderRoute("/ordenes-recepcion/ro-1/recibir")
  const form = await screen.findByRole("form", { name: "Registrar recepción" })
  // La ubicación de recepción por defecto del depósito queda propuesta.
  await waitFor(() =>
    expect(within(form).getByLabelText("Ubicación de recepción")).toHaveValue("loc-1")
  )
  return {
    user,
    form: within(form),
    lotLine: within(screen.getByRole("group", { name: "SKU-LOT — Yogur" })),
    serialLine: within(screen.getByRole("group", { name: "SKU-SER — Notebook" })),
    plainLine: within(screen.getByRole("group", { name: "SKU-001 — Agua mineral 500 ml" })),
  }
}

describe("Registrar recepción", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("exige lote, vencimiento y una serie por unidad antes de llamar a la API", async () => {
    const api = receivingApi()
    const { user, form, lotLine, serialLine } = await openForm()

    // El vencimiento es obligatorio porque el producto lo exige (dato de GET /products/p-2).
    await waitFor(() =>
      expect(lotLine.getByLabelText("Vencimiento")).toHaveAttribute("aria-required", "true")
    )
    await user.type(lotLine.getByLabelText("Cantidad buena"), "3")
    await user.type(serialLine.getByLabelText("Cantidad buena"), "2")
    await user.type(serialLine.getByLabelText("Números de serie"), "NB-1")
    await user.click(form.getByRole("button", { name: "Confirmar recepción" }))

    expect(await lotLine.findByText("Ingresá el lote.")).toBeInTheDocument()
    expect(lotLine.getByText("El producto exige fecha de vencimiento.")).toBeInTheDocument()
    expect(
      serialLine.getByText("Ingresá una serie por unidad: 2 (cargaste 1).")
    ).toBeInTheDocument()
    expect(api.calls("POST /receipt-orders/ro-1/receipts")).toHaveLength(0)
  })

  it("envía solo las líneas con cantidad, con lote, series y productos no esperados", async () => {
    const api = receivingApi({
      "GET /products": page([makeProduct({ id: "p-9", sku: "SKU-EXTRA", name: "Galletitas" })]),
      "POST /receipt-orders/ro-1/receipts": () => jsonResponse(makeReceipt(), 201),
    })
    const { user, form, lotLine, serialLine } = await openForm()

    await user.type(lotLine.getByLabelText("Cantidad buena"), "3")
    await user.type(lotLine.getByLabelText("Cantidad dañada"), "1")
    await user.type(lotLine.getByLabelText("Lote"), "L-77")
    fireEvent.change(lotLine.getByLabelText("Vencimiento"), { target: { value: "2027-03-31" } })
    await user.selectOptions(lotLine.getByLabelText("Ubicación de la línea"), "loc-2")
    await user.type(serialLine.getByLabelText("Cantidad buena"), "2")
    await user.type(serialLine.getByLabelText("Números de serie"), "NB-1{enter}NB-2")

    // Producto no esperado: se agrega con product_id y sin order_line_id.
    const picker = form.getByLabelText("Producto no esperado")
    await waitFor(() =>
      expect(within(picker).getByRole("option", { name: /SKU-EXTRA/ })).toBeInTheDocument()
    )
    await user.selectOptions(picker, "p-9")
    await user.click(form.getByRole("button", { name: "Agregar" }))
    const extra = within(await screen.findByRole("group", { name: "SKU-EXTRA — Galletitas" }))
    expect(extra.getByText("No esperado: queda en inspección")).toBeInTheDocument()
    await user.type(extra.getByLabelText("Cantidad buena"), "4")

    await user.click(form.getByRole("button", { name: "Confirmar recepción" }))

    await waitFor(() => expect(api.calls("POST /receipt-orders/ro-1/receipts")).toHaveLength(1))
    expect(api.calls("POST /receipt-orders/ro-1/receipts")[0].body).toEqual({
      location_id: "loc-1",
      notes: null,
      lines: [
        {
          order_line_id: "ol-2",
          quantity: "3",
          damaged_quantity: "1",
          lot_code: "L-77",
          manufactured_on: null,
          expires_on: "2027-03-31",
          location_id: "loc-2",
        },
        {
          order_line_id: "ol-3",
          quantity: "2",
          damaged_quantity: "0",
          serial_numbers: ["NB-1", "NB-2"],
        },
        { product_id: "p-9", quantity: "4", damaged_quantity: "0" },
      ],
    })
    // Tras confirmar, se navega al detalle de la recepción.
    expect(await screen.findByRole("heading", { name: "RCP-000001" })).toBeInTheDocument()
  })

  it("ubica en la línea correcta los errores 422 del backend", async () => {
    receivingApi({
      "POST /receipt-orders/ro-1/receipts": () =>
        apiError(422, "validation_error", "Los datos enviados no son válidos.", {
          errors: { json: { lines: { "0": { lot_code: ["El lote está bloqueado."] } } } },
        }),
    })
    const { user, form, lotLine } = await openForm()
    await user.type(lotLine.getByLabelText("Cantidad buena"), "3")
    await user.type(lotLine.getByLabelText("Lote"), "L-BLOQ")
    fireEvent.change(lotLine.getByLabelText("Vencimiento"), { target: { value: "2027-03-31" } })
    await user.click(form.getByRole("button", { name: "Confirmar recepción" }))

    // La línea 0 del cuerpo enviado es la línea 1 del formulario (la primera no tenía cantidad).
    expect(await lotLine.findByText("El lote está bloqueado.")).toBeInTheDocument()
    expect(lotLine.getByLabelText("Lote")).toHaveAttribute("aria-invalid", "true")
  })

  it("muestra el error de negocio 409 como mensaje general", async () => {
    receivingApi({
      "POST /receipt-orders/ro-1/receipts": () =>
        apiError(409, "serial_in_stock", "La serie NB-1 ya tiene existencia."),
    })
    const { user, form, plainLine } = await openForm()
    await user.type(plainLine.getByLabelText("Cantidad buena"), "5")
    await user.click(form.getByRole("button", { name: "Confirmar recepción" }))
    expect(await form.findByText(/La serie NB-1 ya tiene existencia/)).toBeInTheDocument()
  })

  it("no ofrece ubicaciones bloqueadas para entrada; las bloqueadas solo para salida sí", async () => {
    receivingApi({
      "GET /locations": page([
        makeLocation(),
        makeLocation({
          id: "loc-in",
          code: "P3",
          full_code: "DEP1/A/P3",
          name: null,
          location_type: "POSITION",
          special_purpose: null,
          inbound_blocked: true,
        }),
        makeLocation({
          id: "loc-out",
          code: "P4",
          full_code: "DEP1/A/P4",
          name: null,
          location_type: "POSITION",
          special_purpose: null,
          outbound_blocked: true,
        }),
      ]),
    })
    const { form } = await openForm()
    const options = within(form.getByLabelText("Ubicación de recepción"))
      .getAllByRole("option")
      .map((option) => option.textContent)
    expect(options).toContain("DEP1/A/P4 (bloqueada para salida)")
    expect(options.some((label) => label?.includes("DEP1/A/P3"))).toBe(false)
  })

  describe("Idempotency-Key", () => {
    const KEY_FORMAT = /^[A-Za-z0-9_-]{8,64}$/
    const POST = "POST /receipt-orders/ro-1/receipts"
    const keyOf = (api: ReturnType<typeof receivingApi>, index: number) =>
      api.calls(POST)[index].headers.get("Idempotency-Key")

    it("reutiliza la misma clave al reintentar tras un error de red", async () => {
      let attempt = 0
      const api = receivingApi({
        [POST]: () => {
          attempt += 1
          if (attempt === 1) throw new TypeError("Failed to fetch")
          return jsonResponse(makeReceipt(), 201)
        },
      })
      const { user, form, plainLine } = await openForm()
      await user.type(plainLine.getByLabelText("Cantidad buena"), "5")
      await user.click(form.getByRole("button", { name: "Confirmar recepción" }))
      expect(await form.findByText(/No se pudo establecer conexión/)).toBeInTheDocument()

      await user.click(form.getByRole("button", { name: "Confirmar recepción" }))
      expect(await screen.findByRole("heading", { name: "RCP-000001" })).toBeInTheDocument()
      expect(api.calls(POST)).toHaveLength(2)
      expect(keyOf(api, 0)).toMatch(KEY_FORMAT)
      expect(keyOf(api, 1)).toBe(keyOf(api, 0))
    })

    it("genera una clave nueva si el usuario cambia los datos tras un rechazo 4xx", async () => {
      let attempt = 0
      const api = receivingApi({
        [POST]: () => {
          attempt += 1
          return attempt <= 2
            ? apiError(422, "validation_error", "Los datos enviados no son válidos.", {
                errors: { json: { lines: { "0": { quantity: ["Cantidad inválida."] } } } },
              })
            : jsonResponse(makeReceipt(), 201)
        },
      })
      const { user, form, plainLine } = await openForm()
      await user.type(plainLine.getByLabelText("Cantidad buena"), "5")
      await user.click(form.getByRole("button", { name: "Confirmar recepción" }))
      expect(await plainLine.findByText("Cantidad inválida.")).toBeInTheDocument()

      // Reenviar exactamente lo mismo conserva la clave.
      await user.click(form.getByRole("button", { name: "Confirmar recepción" }))
      await waitFor(() => expect(api.calls(POST)).toHaveLength(2))
      expect(keyOf(api, 1)).toBe(keyOf(api, 0))

      await user.clear(plainLine.getByLabelText("Cantidad buena"))
      await user.type(plainLine.getByLabelText("Cantidad buena"), "4")
      await user.click(form.getByRole("button", { name: "Confirmar recepción" }))
      await waitFor(() => expect(api.calls(POST)).toHaveLength(3))
      expect(keyOf(api, 2)).toMatch(KEY_FORMAT)
      expect(keyOf(api, 2)).not.toBe(keyOf(api, 0))
      expect(await screen.findByRole("heading", { name: "RCP-000001" })).toBeInTheDocument()
    })

    it("un 200 con Idempotent-Replayed se trata como éxito y navega al detalle", async () => {
      const api = receivingApi({
        [POST]: () => jsonResponse(makeReceipt(), 200, { "Idempotent-Replayed": "true" }),
      })
      const { user, form, plainLine } = await openForm()
      await user.type(plainLine.getByLabelText("Cantidad buena"), "5")
      await user.click(form.getByRole("button", { name: "Confirmar recepción" }))
      expect(await screen.findByRole("heading", { name: "RCP-000001" })).toBeInTheDocument()
      expect(api.calls(POST)).toHaveLength(1)
      expect(keyOf(api, 0)).toMatch(KEY_FORMAT)
    })

    it("muestra los códigos de idempotencia y de ubicación bloqueada para entrada", async () => {
      let attempt = 0
      receivingApi({
        [POST]: () => {
          attempt += 1
          return attempt === 1
            ? apiError(409, "idempotency_key_conflict", "Conflicto de clave.")
            : apiError(409, "location_inbound_blocked", "Ubicación bloqueada.")
        },
      })
      const { user, form, plainLine } = await openForm()
      await user.type(plainLine.getByLabelText("Cantidad buena"), "5")
      await user.click(form.getByRole("button", { name: "Confirmar recepción" }))
      expect(
        await form.findByText(/Este envío ya se había registrado con otros datos/)
      ).toBeInTheDocument()

      await user.click(form.getByRole("button", { name: "Confirmar recepción" }))
      // `location_inbound_blocked` se asigna al campo de la ubicación de recepción.
      expect(await form.findByText(/La ubicación está bloqueada para entrada/)).toBeInTheDocument()
      expect(form.getByLabelText("Ubicación de recepción")).toHaveAttribute("aria-invalid", "true")
    })
  })
})
