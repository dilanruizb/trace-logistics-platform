import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { apiError, mockApi, page } from "@/test/fetch-mock"
import { makePickingDifference, makePickingLine, makePickingOrder } from "@/test/order-fixtures"
import { authResponse, jsonResponse, renderRoute } from "@/test/render"

const twoLines = makePickingOrder({
  lines: [
    makePickingLine({ id: "pl-1", sequence: 1, from_location_code: "DEP1/A/01/01" }),
    makePickingLine({
      id: "pl-2",
      sequence: 2,
      from_location_code: "DEP1/B/02/01",
      lot_code: "L-9",
      quantity_to_pick: "4.000",
    }),
  ],
})

describe("Preparación (picking)", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("muestra el recorrido en orden con ubicación y cantidad a recoger", async () => {
    mockApi({ "GET /picking-orders/pk-1": twoLines })
    renderRoute("/preparacion/pk-1")
    const list = within(await screen.findByRole("list", { name: "Líneas a recoger" }))
    const items = list.getAllByRole("listitem")
    expect(items).toHaveLength(2)
    expect(within(items[0]).getByText("DEP1/A/01/01")).toBeInTheDocument()
    expect(within(items[1]).getByText("Lote L-9")).toBeInTheDocument()
    expect(within(items[1]).getByText("4")).toBeInTheDocument()
    // Completar queda deshabilitado mientras haya líneas sin confirmar.
    expect(screen.getByRole("button", { name: "Completar" })).toBeDisabled()
  })

  it("confirmar menos de lo indicado exige motivo y lo envía con las notas", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /picking-orders/pk-1": twoLines,
      "POST /picking-orders/pk-1/lines/pl-1/confirm": () => jsonResponse(twoLines),
    })
    renderRoute("/preparacion/pk-1")
    await user.click(await screen.findByRole("button", { name: "Confirmar línea 1" }))
    const form = within(await screen.findByRole("form", { name: "Confirmar línea" }))
    const quantity = form.getByLabelText("Cantidad recogida")
    expect(quantity).toHaveValue("10")
    expect(form.queryByLabelText("Motivo de la diferencia")).not.toBeInTheDocument()

    await user.clear(quantity)
    await user.type(quantity, "7")
    await user.click(form.getByRole("button", { name: "Confirmar" }))
    expect(await form.findByText("Indicá el motivo de la diferencia.")).toBeInTheDocument()
    expect(api.calls("POST /picking-orders/pk-1/lines/pl-1/confirm")).toHaveLength(0)

    await user.selectOptions(form.getByLabelText("Motivo de la diferencia"), "DAMAGED")
    await user.type(form.getByLabelText("Notas de la diferencia"), "3 cajas rotas")
    await user.click(form.getByRole("button", { name: "Confirmar" }))
    await waitFor(() =>
      expect(api.calls("POST /picking-orders/pk-1/lines/pl-1/confirm")).toHaveLength(1)
    )
    expect(api.calls("POST /picking-orders/pk-1/lines/pl-1/confirm")[0].body).toEqual({
      picked_quantity: "7",
      difference_reason: "DAMAGED",
      difference_notes: "3 cajas rotas",
    })
  })

  it("confirmar lo completo no pide motivo y muestra picking_mismatch del backend", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /picking-orders/pk-1": twoLines,
      "POST /picking-orders/pk-1/lines/pl-1/confirm": () => apiError(409, "picking_mismatch"),
    })
    renderRoute("/preparacion/pk-1")
    await user.click(await screen.findByRole("button", { name: "Confirmar línea 1" }))
    const form = within(await screen.findByRole("form", { name: "Confirmar línea" }))
    await user.click(form.getByRole("button", { name: "Confirmar" }))
    expect(await form.findByText(/no coinciden con los indicados/)).toBeInTheDocument()
    expect(api.calls("POST /picking-orders/pk-1/lines/pl-1/confirm")[0].body).toEqual({
      picked_quantity: "10",
    })
  })

  it("pendiente asignada a otro operador: avisa y no deja iniciar sin picking.manage", async () => {
    mockApi({
      "GET /picking-orders/pk-1": makePickingOrder({
        status: "PENDING",
        started_at: null,
        assigned_to: { id: "u-77", full_name: "Pablo Preparador" },
      }),
    })
    renderRoute("/preparacion/pk-1", {
      session: authResponse({ permissions: ["picking.read", "picking.execute"] }),
    })
    expect(await screen.findByText("Asignada a Pablo Preparador")).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Iniciar preparación" })).toBeDisabled()
    expect(screen.queryByRole("button", { name: "Cancelar" })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /Asignar/ })).not.toBeInTheDocument()
    // Sin iniciar no se confirman líneas.
    expect(screen.queryByRole("button", { name: "Confirmar línea 1" })).not.toBeInTheDocument()
  })

  it("inicia una preparación pendiente", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /picking-orders/pk-1": makePickingOrder({ status: "PENDING", started_at: null }),
      "POST /picking-orders/pk-1/start": () => jsonResponse(makePickingOrder()),
    })
    renderRoute("/preparacion/pk-1")
    await user.click(await screen.findByRole("button", { name: "Iniciar preparación" }))
    const confirm = within(await screen.findByRole("alertdialog"))
    await user.click(confirm.getByRole("button", { name: "Iniciar" }))
    await waitFor(() => expect(api.calls("POST /picking-orders/pk-1/start")).toHaveLength(1))
  })

  it("lista con filtro 'Asignadas a mí'", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /picking-orders": page([twoLines]),
      "GET /customers": page([]),
      "GET /warehouses": page([]),
    })
    renderRoute("/preparacion")
    expect(await screen.findByRole("link", { name: "PICK-000001" })).toBeInTheDocument()
    expect(screen.getByText("0/2")).toBeInTheDocument()
    await user.click(screen.getByRole("checkbox", { name: "Asignadas a mí" }))
    await waitFor(() =>
      expect(
        new URLSearchParams(api.calls("GET /picking-orders").at(-1)!.search).get("assigned_to_me")
      ).toBe("true")
    )
  })

  it("revisa una diferencia de picking con notas (orders.manage)", async () => {
    const user = userEvent.setup()
    const difference = makePickingDifference({
      id: "d-1",
      lot_id: "lot-1",
      lot_code: "L-9",
      notes: "Cajas rotas",
    })
    const api = mockApi({
      "GET /picking-differences": page([difference]),
      "GET /customers": page([]),
      "GET /warehouses": page([]),
      "POST /picking-differences/d-1/review": () => jsonResponse({ ...difference, reviewed: true }),
    })
    renderRoute("/diferencias-picking")
    expect(await screen.findByText("DEP1/A/01/03 · Lote L-9")).toBeInTheDocument()
    await user.click(
      await screen.findByRole("button", {
        name: "Revisar diferencia de SKU-001 — Agua mineral 500 ml",
      })
    )
    const dialog = within(await screen.findByRole("dialog"))
    await user.type(dialog.getByLabelText("Notas de la revisión"), "Se dio de baja lo dañado")
    await user.click(dialog.getByRole("button", { name: "Marcar como revisada" }))
    await waitFor(() => expect(api.calls("POST /picking-differences/d-1/review")).toHaveLength(1))
    expect(api.calls("POST /picking-differences/d-1/review")[0].body).toEqual({
      notes: "Se dio de baja lo dañado",
    })
  })

  it("filtra diferencias sin revisar con reviewed=false", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /picking-differences": page([makePickingDifference()]),
      "GET /customers": page([]),
      "GET /warehouses": page([]),
    })
    renderRoute("/diferencias-picking")
    expect(await screen.findByText("DEP1/A/01/03")).toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText("Filtrar por revisión"), "pendientes")
    await waitFor(() =>
      expect(
        new URLSearchParams(api.calls("GET /picking-differences").at(-1)!.search).get("reviewed")
      ).toBe("false")
    )
  })

  it("asigna con los candidatos de la preparación (assignable-users), no con /users", async () => {
    const user = userEvent.setup()
    const pending = makePickingOrder({ status: "PENDING", started_at: null })
    const api = mockApi({
      "GET /picking-orders/pk-1": pending,
      "GET /picking-orders/pk-1/assignable-users": [
        { id: "u-5", full_name: "Pablo Picker" },
        { id: "u-6", full_name: "Olga Operadora" },
      ],
      "POST /picking-orders/pk-1/assign": () =>
        jsonResponse({ ...pending, assigned_to: { id: "u-6", full_name: "Olga Operadora" } }),
    })
    renderRoute("/preparacion/pk-1")
    await user.click(await screen.findByRole("button", { name: "Asignar" }))
    const form = within(await screen.findByRole("form", { name: "Asignar" }))
    const operator = form.getByLabelText("Operador")
    await waitFor(() => expect(within(operator).getAllByRole("option")).toHaveLength(3))
    await user.selectOptions(operator, "u-6")
    await user.click(form.getByRole("button", { name: "Asignar" }))
    await waitFor(() => expect(api.calls("POST /picking-orders/pk-1/assign")).toHaveLength(1))
    expect(api.calls("POST /picking-orders/pk-1/assign")[0].body).toEqual({
      assigned_to_id: "u-6",
    })
    expect(api.calls("GET /users")).toHaveLength(0)
  })

  it("en unidades discretas exige cantidades enteras al confirmar", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /picking-orders/pk-1": makePickingOrder({
        lines: [makePickingLine({ unit_of_measure: "BOX", quantity_to_pick: "4.000" })],
      }),
    })
    renderRoute("/preparacion/pk-1")
    await user.click(await screen.findByRole("button", { name: "Confirmar línea 1" }))
    const form = within(await screen.findByRole("form", { name: "Confirmar línea" }))
    expect(form.getByText("Caja")).toBeInTheDocument()
    const quantity = form.getByLabelText("Cantidad recogida")
    await user.clear(quantity)
    await user.type(quantity, "2.5")
    await user.click(form.getByRole("button", { name: "Confirmar" }))
    expect(await form.findByText("La cantidad debe ser un número entero.")).toBeInTheDocument()
    expect(api.calls("POST /picking-orders/pk-1/lines/pl-1/confirm")).toHaveLength(0)
  })

  it("los usuarios de cliente no acceden a la preparación aunque tengan el permiso", async () => {
    mockApi()
    const { router } = renderRoute("/preparacion/pk-1", {
      session: authResponse({
        user_type: "external",
        customer: { id: "c-1", business_name: "Distribuidora Norte S.A." },
        permissions: ["picking.read", "picking.execute"],
      }),
    })
    await waitFor(() => expect(router.state.location.pathname).toBe("/403"))
  })
})
