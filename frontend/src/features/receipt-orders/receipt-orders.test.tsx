import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { makeCustomer, makeProduct } from "@/test/catalog-fixtures"
import { mockApi, page } from "@/test/fetch-mock"
import { makeReceiptOrder, makeWarehouse } from "@/test/inventory-fixtures"
import { authResponse, jsonResponse, renderRoute } from "@/test/render"

describe("Órdenes de recepción", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("crea una orden con varias líneas, sin productos repetidos ni decimales en unidades", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /customers": page([makeCustomer()]),
      "GET /warehouses": page([makeWarehouse()]),
      "GET /products": page([
        makeProduct(),
        makeProduct({ id: "p-2", sku: "SKU-KG", name: "Harina", unit_of_measure: "KG" }),
      ]),
      "POST /receipt-orders": () => jsonResponse(makeReceiptOrder(), 201),
      "GET /receipt-orders/ro-1": makeReceiptOrder(),
      "GET /receipts": page([]),
      "GET /discrepancies": page([]),
    })
    renderRoute("/ordenes-recepcion/nueva")
    const form = within(await screen.findByRole("form", { name: "Orden de recepción" }))

    const customer = form.getByLabelText("Cliente")
    await waitFor(() => expect(within(customer).getAllByRole("option")).toHaveLength(2))
    await user.selectOptions(customer, "c-1")
    const warehouse = form.getByLabelText("Depósito")
    await waitFor(() => expect(within(warehouse).getAllByRole("option")).toHaveLength(2))
    await user.selectOptions(warehouse, "w-1")
    await user.type(form.getByLabelText("Proveedor"), "Proveedor Uno")

    const line1 = within(screen.getByRole("group", { name: "Línea 1" }))
    const picker1 = line1.getByLabelText("Producto")
    await waitFor(() => expect(within(picker1).getAllByRole("option")).toHaveLength(3))
    await user.selectOptions(picker1, "p-1")
    await user.type(line1.getByLabelText("Cantidad esperada"), "2,5")

    await user.click(form.getByRole("button", { name: "Agregar producto" }))
    const line2 = within(screen.getByRole("group", { name: "Línea 2" }))
    const picker2 = line2.getByLabelText("Producto")
    await waitFor(() => expect(within(picker2).getAllByRole("option")).toHaveLength(3))
    await user.selectOptions(picker2, "p-1")
    await user.type(line2.getByLabelText("Cantidad esperada"), "1")

    await user.click(form.getByRole("button", { name: "Crear orden" }))
    expect(await line1.findByText("La cantidad debe ser un número entero.")).toBeInTheDocument()
    expect(line2.getByText("El producto ya está en otra línea.")).toBeInTheDocument()
    expect(api.calls("POST /receipt-orders")).toHaveLength(0)

    await user.clear(line1.getByLabelText("Cantidad esperada"))
    await user.type(line1.getByLabelText("Cantidad esperada"), "24")
    await user.selectOptions(picker2, "p-2")
    await user.clear(line2.getByLabelText("Cantidad esperada"))
    await user.type(line2.getByLabelText("Cantidad esperada"), "12,750")
    await user.click(form.getByRole("button", { name: "Crear orden" }))

    await waitFor(() => expect(api.calls("POST /receipt-orders")).toHaveLength(1))
    expect(api.calls("POST /receipt-orders")[0].body).toEqual({
      customer_id: "c-1",
      warehouse_id: "w-1",
      supplier_name: "Proveedor Uno",
      supplier_reference: null,
      expected_date: null,
      notes: null,
      lines: [
        { product_id: "p-1", expected_quantity: "24", notes: null },
        { product_id: "p-2", expected_quantity: "12.750", notes: null },
      ],
    })
    expect(await screen.findByRole("heading", { name: "REC-000001" })).toBeInTheDocument()
  })

  it("cierra la orden con motivo y ofrece cancelar solo si no tiene recepciones", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /receipt-orders/ro-1": makeReceiptOrder({
        status: "PARTIALLY_RECEIVED",
        receipts_count: 1,
      }),
      "GET /receipts": page([]),
      "GET /discrepancies": page([]),
      "POST /receipt-orders/ro-1/close": () => jsonResponse(makeReceiptOrder({ status: "CLOSED" })),
    })
    renderRoute("/ordenes-recepcion/ro-1")
    expect(await screen.findByRole("link", { name: "Registrar recepción" })).toHaveAttribute(
      "href",
      "/ordenes-recepcion/ro-1/recibir"
    )
    expect(screen.queryByRole("button", { name: "Cancelar orden" })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Editar" })).not.toBeInTheDocument()

    await user.click(screen.getByRole("button", { name: "Cerrar" }))
    const dialog = within(await screen.findByRole("dialog"))
    await user.click(dialog.getByRole("button", { name: "Cerrar orden" }))
    expect(await dialog.findByText("Ingresá el motivo.")).toBeInTheDocument()
    await user.type(dialog.getByLabelText("Motivo"), "El proveedor no enviará el resto")
    await user.click(dialog.getByRole("button", { name: "Cerrar orden" }))
    await waitFor(() => expect(api.calls("POST /receipt-orders/ro-1/close")).toHaveLength(1))
    expect(api.calls("POST /receipt-orders/ro-1/close")[0].body).toEqual({
      reason: "El proveedor no enviará el resto",
    })
  })

  it("sin receipts.create solo consulta la orden", async () => {
    mockApi({
      "GET /receipt-orders/ro-1": makeReceiptOrder(),
      "GET /receipts": page([]),
      "GET /discrepancies": page([]),
    })
    renderRoute("/ordenes-recepcion/ro-1", {
      session: authResponse({ permissions: ["receipts.read", "warehouses.read"] }),
    })
    expect(await screen.findByRole("heading", { name: "REC-000001" })).toBeInTheDocument()
    expect(screen.queryByRole("link", { name: "Registrar recepción" })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Cerrar" })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Cancelar orden" })).not.toBeInTheDocument()
  })
})
