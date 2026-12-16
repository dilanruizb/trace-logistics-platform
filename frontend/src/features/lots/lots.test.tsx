import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"

import { makeCustomer, makeLot, makeProduct, makeSerial } from "@/test/catalog-fixtures"
import { apiError, mockApi, page } from "@/test/fetch-mock"
import { authResponse, jsonResponse, renderRoute, testUser } from "@/test/render"

const lotProduct = makeProduct({ tracking_type: "LOT", requires_expiration: true })

describe("Lotes", () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it("filtra por vencidos y exige vencimiento si el producto lo requiere", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /customers": page([makeCustomer()]),
      "GET /products": page([lotProduct]),
      "GET /lots": page([makeLot({ is_expired: true, expires_on: "2026-01-01" })]),
      "POST /lots": () =>
        apiError(409, "lot_already_exists", "El lote ya existe para el producto."),
    })
    renderRoute("/lotes")

    expect(await screen.findByText("Vencido")).toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText("Filtrar por vencimiento"), "vencidos")
    await waitFor(() =>
      expect(api.calls("GET /lots").some((r) => r.search.includes("expired=true"))).toBe(true)
    )

    await user.click(screen.getByRole("button", { name: "Nuevo lote" }))
    const dialog = within(await screen.findByRole("dialog", { name: "Nuevo lote" }))
    const productSelect = dialog.getByLabelText("Producto")
    await waitFor(() =>
      expect(within(productSelect).getByRole("option", { name: /SKU-001/ })).toBeInTheDocument()
    )
    // El selector solo pide productos activos con seguimiento por lote.
    expect(
      api
        .calls("GET /products")
        .some((r) => r.search.includes("tracking_type=LOT") && r.search.includes("is_active=true"))
    ).toBe(true)
    await user.selectOptions(productSelect, "p-1")
    await user.type(dialog.getByLabelText("Código de lote"), "L-2026-01")
    await user.click(dialog.getByRole("button", { name: "Crear lote" }))
    expect(await dialog.findByText("El producto exige fecha de vencimiento.")).toBeInTheDocument()
    expect(api.calls("POST /lots")).toHaveLength(0)

    await user.type(dialog.getByLabelText("Fecha de vencimiento"), "2027-06-30")
    await user.click(dialog.getByRole("button", { name: "Crear lote" }))
    expect(await dialog.findByText("El lote ya existe para el producto.")).toBeInTheDocument()
    expect(api.calls("POST /lots")[0].body).toEqual({
      product_id: "p-1",
      lot_code: "L-2026-01",
      manufactured_on: null,
      expires_on: "2027-06-30",
      status: "ACTIVE",
      notes: null,
    })
  })

  it("confirma el cambio de estado de un lote", async () => {
    const user = userEvent.setup()
    const api = mockApi({
      "GET /customers": page([]),
      "GET /products": page([]),
      "GET /lots": page([makeLot()]),
      "PATCH /lots/l-1": () => jsonResponse(makeLot({ status: "QUARANTINE" })),
    })
    renderRoute("/lotes")
    await user.click(await screen.findByRole("button", { name: "Acciones para el lote L-2026-01" }))
    await user.click(await screen.findByRole("menuitem", { name: "Poner en cuarentena" }))
    const dialog = within(await screen.findByRole("alertdialog"))
    await user.click(dialog.getByRole("button", { name: "Poner en cuarentena" }))

    await waitFor(() => expect(api.calls("PATCH /lots/l-1")).toHaveLength(1))
    expect(api.calls("PATCH /lots/l-1")[0].body).toEqual({ status: "QUARANTINE" })
  })

  describe("reactivación (permiso lots.release)", () => {
    const WITHOUT_RELEASE = authResponse({
      permissions: testUser.permissions.filter((code) => code !== "lots.release"),
    })

    function lotsApi(lot = makeLot({ status: "BLOCKED" })) {
      return mockApi({
        "GET /customers": page([]),
        "GET /products": page([]),
        "GET /lots": page([lot]),
        "PATCH /lots/l-1": (request) =>
          jsonResponse(makeLot({ ...(request.body as object), status: "ACTIVE" })),
      })
    }

    it("reactivar un lote bloqueado pide motivo obligatorio y lo envía como status_reason", async () => {
      const user = userEvent.setup()
      const api = lotsApi()
      renderRoute("/lotes")
      await user.click(
        await screen.findByRole("button", { name: "Acciones para el lote L-2026-01" })
      )
      await user.click(await screen.findByRole("menuitem", { name: "Reactivar" }))
      const dialog = within(
        await screen.findByRole("dialog", { name: "¿Reactivar el lote L-2026-01?" })
      )

      await user.click(dialog.getByRole("button", { name: "Reactivar" }))
      expect(await dialog.findByText("Ingresá el motivo.")).toBeInTheDocument()
      await user.type(dialog.getByLabelText("Motivo de la reactivación"), "ok")
      await user.click(dialog.getByRole("button", { name: "Reactivar" }))
      expect(
        await dialog.findByText("El motivo debe tener al menos 5 caracteres.")
      ).toBeInTheDocument()
      expect(api.calls("PATCH /lots/l-1")).toHaveLength(0)

      await user.clear(dialog.getByLabelText("Motivo de la reactivación"))
      await user.type(
        dialog.getByLabelText("Motivo de la reactivación"),
        "Control de calidad aprobado"
      )
      await user.click(dialog.getByRole("button", { name: "Reactivar" }))
      await waitFor(() => expect(api.calls("PATCH /lots/l-1")).toHaveLength(1))
      expect(api.calls("PATCH /lots/l-1")[0].body).toEqual({
        status: "ACTIVE",
        status_reason: "Control de calidad aprobado",
      })
    })

    it("sin lots.release no ofrece ACTIVE desde cuarentena (menú ni formulario)", async () => {
      const user = userEvent.setup()
      lotsApi(makeLot({ status: "QUARANTINE" }))
      renderRoute("/lotes", { session: WITHOUT_RELEASE })
      await user.click(
        await screen.findByRole("button", { name: "Acciones para el lote L-2026-01" })
      )
      expect(await screen.findByRole("menuitem", { name: "Bloquear" })).toBeInTheDocument()
      expect(screen.queryByRole("menuitem", { name: "Reactivar" })).not.toBeInTheDocument()
      expect(screen.queryByRole("menuitem", { name: "Activar" })).not.toBeInTheDocument()
      // Tampoco se puede salir de cuarentena por "inactivo" (evitaría lots.release).
      expect(screen.queryByRole("menuitem", { name: "Desactivar" })).not.toBeInTheDocument()

      await user.click(screen.getByRole("menuitem", { name: "Editar" }))
      const dialog = within(await screen.findByRole("dialog", { name: "Editar lote L-2026-01" }))
      const options = within(dialog.getByLabelText("Estado"))
        .getAllByRole("option")
        .map((option) => option.textContent)
      expect(options).not.toContain("Activo")
      expect(options).not.toContain("Inactivo")
      expect(options).toContain("En cuarentena")
    })

    it("un lote inactivo se puede activar sin motivo aunque falte lots.release", async () => {
      const user = userEvent.setup()
      const api = lotsApi(makeLot({ status: "INACTIVE" }))
      renderRoute("/lotes", { session: WITHOUT_RELEASE })
      await user.click(
        await screen.findByRole("button", { name: "Acciones para el lote L-2026-01" })
      )
      await user.click(await screen.findByRole("menuitem", { name: "Activar" }))
      const dialog = within(await screen.findByRole("alertdialog"))
      await user.click(dialog.getByRole("button", { name: "Activar" }))
      await waitFor(() => expect(api.calls("PATCH /lots/l-1")).toHaveLength(1))
      expect(api.calls("PATCH /lots/l-1")[0].body).toEqual({ status: "ACTIVE" })
    })

    it("desde el formulario de edición la reactivación exige el motivo", async () => {
      const user = userEvent.setup()
      const api = lotsApi()
      renderRoute("/lotes")
      await user.click(
        await screen.findByRole("button", { name: "Acciones para el lote L-2026-01" })
      )
      await user.click(await screen.findByRole("menuitem", { name: "Editar" }))
      const dialog = within(await screen.findByRole("dialog", { name: "Editar lote L-2026-01" }))
      expect(dialog.queryByLabelText("Motivo de la reactivación")).not.toBeInTheDocument()
      await user.selectOptions(dialog.getByLabelText("Estado"), "ACTIVE")
      await user.click(dialog.getByRole("button", { name: "Guardar cambios" }))
      expect(await dialog.findByText("Ingresá el motivo de la reactivación.")).toBeInTheDocument()
      expect(api.calls("PATCH /lots/l-1")).toHaveLength(0)

      await user.type(dialog.getByLabelText("Motivo de la reactivación"), "Liberado por QA")
      await user.click(dialog.getByRole("button", { name: "Guardar cambios" }))
      await waitFor(() => expect(api.calls("PATCH /lots/l-1")).toHaveLength(1))
      expect(api.calls("PATCH /lots/l-1")[0].body).toEqual({
        status: "ACTIVE",
        status_reason: "Liberado por QA",
      })
    })

    it("reactivar una serie bloqueada pide motivo; sin permiso no se ofrece", async () => {
      const user = userEvent.setup()
      const api = mockApi({
        "GET /customers": page([]),
        "GET /products": page([]),
        "GET /serials": page([makeSerial({ status: "BLOCKED" })]),
        "PATCH /serials/s-1": () => jsonResponse(makeSerial()),
      })
      const view = renderRoute("/series")
      await user.click(
        await screen.findByRole("button", { name: "Acciones para el número de serie NS-0001" })
      )
      await user.click(await screen.findByRole("menuitem", { name: "Reactivar" }))
      const dialog = within(
        await screen.findByRole("dialog", { name: "¿Reactivar el número de serie NS-0001?" })
      )
      await user.type(dialog.getByLabelText("Motivo de la reactivación"), "Serie verificada")
      await user.click(dialog.getByRole("button", { name: "Reactivar" }))
      await waitFor(() => expect(api.calls("PATCH /serials/s-1")).toHaveLength(1))
      expect(api.calls("PATCH /serials/s-1")[0].body).toEqual({
        status: "ACTIVE",
        status_reason: "Serie verificada",
      })
      view.unmount()

      renderRoute("/series", { session: WITHOUT_RELEASE })
      await user.click(
        await screen.findByRole("button", { name: "Acciones para el número de serie NS-0001" })
      )
      expect(await screen.findByRole("menuitem", { name: "Editar" })).toBeInTheDocument()
      expect(screen.queryByRole("menuitem", { name: "Reactivar" })).not.toBeInTheDocument()
      // Salir del bloqueo hacia inactivo también exige lots.release.
      expect(screen.queryByRole("menuitem", { name: "Desactivar" })).not.toBeInTheDocument()
    })
  })
})
